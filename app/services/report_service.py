# app/services/report_service.py
import os
from datetime import date, datetime, time
from sqlalchemy.orm import Session
from app.services.approval_service import approvals_by_number
from app.database.models import (
    Issuance, ProjectMember, Project, Payment, OperationLog
)


def get_project_amount_summary(session: Session, project_id: int) -> dict:
    """名簿1件の請求総額・入金額・入金件数・未回収を返す。

    請求書だけを対象にする。全種別を合算すると、同じ会員の請求書と
    領収書が重複して計上され、総額が実際の請求額より大きくなる。
    """
    total = sum(
        int(i.amount) for i in
        session.query(Issuance).filter_by(
            project_id=project_id, doc_type="invoice").all())
    payments = (
        session.query(Payment).join(
            Issuance, Payment.issuance_id == Issuance.id
        ).filter(
            Issuance.project_id == project_id,
            Issuance.doc_type == "invoice",
        ).all())
    paid = sum(int(p.amount) for p in payments)
    return {"total": total, "paid": paid, "unpaid": total - paid,
            "paid_count": len(payments)}


def get_project_amount_summary_bulk(session: Session,
                                    project_ids: list[int]) -> dict[int, dict]:
    """複数名簿の請求金額集計をまとめて取得する（名簿一覧・レポート画面のN+1解消用）。"""
    if not project_ids:
        return {}
    from sqlalchemy import func
    totals = dict(
        session.query(Issuance.project_id, func.sum(Issuance.amount))
        .filter(Issuance.project_id.in_(project_ids), Issuance.doc_type == "invoice")
        .group_by(Issuance.project_id).all())
    payment_rows = (
        session.query(Issuance.project_id, func.sum(Payment.amount), func.count(Payment.id))
        .join(Issuance, Payment.issuance_id == Issuance.id)
        .filter(Issuance.project_id.in_(project_ids), Issuance.doc_type == "invoice")
        .group_by(Issuance.project_id).all())
    paid_map = {pid: (int(s or 0), c) for pid, s, c in payment_rows}
    result = {}
    for pid in project_ids:
        total = int(totals.get(pid, 0) or 0)
        paid, paid_count = paid_map.get(pid, (0, 0))
        result[pid] = {"total": total, "paid": paid, "unpaid": total - paid,
                       "paid_count": paid_count}
    return result


def get_unpaid_report(session: Session,
                      fiscal_year: int | None = None,
                      project_id: int | None = None) -> list[dict]:
    q = (session.query(Issuance, Project)
         .join(Project, Issuance.project_id == Project.id)
         .filter(Issuance.status.in_(["準備中", "発行済み"])))
    if fiscal_year:
        q = q.filter(Project.fiscal_year == fiscal_year)
    if project_id:
        q = q.filter(Issuance.project_id == project_id)

    rows = []
    for iss, proj in q.all():
        pm = session.get(ProjectMember, iss.project_member_id) if iss.project_member_id else None
        description = "、".join(l.item_name for l in iss.lines if l.item_name)
        rows.append({
            "doc_number":          iss.doc_number,
            "project_name":        proj.name,
            "fiscal_year":         proj.fiscal_year,
            "organization_name":   iss.recipient_organization or (pm.organization_name if pm else ""),
            "representative_name": iss.recipient_name or (pm.representative_name if pm else ""),
            "description":         description,
            "member_number":       "",
            "amount":              int(iss.amount),
            "status":              iss.status,
            "doc_type":            iss.doc_type,
        })
    return rows


def get_payment_report(session: Session,
                       fiscal_year: int | None = None,
                       project_id: int | None = None) -> list[dict]:
    q = (session.query(Payment, Issuance, Project)
         .join(Issuance, Payment.issuance_id == Issuance.id)
         .join(Project, Issuance.project_id == Project.id))
    if fiscal_year:
        q = q.filter(Project.fiscal_year == fiscal_year)
    if project_id:
        q = q.filter(Issuance.project_id == project_id)
    q = q.order_by(Payment.payment_date.desc())

    rows = []
    for payment, iss, proj in q.all():
        description = "、".join(l.item_name for l in iss.lines if l.item_name)
        rows.append({
            "payment_date":   payment.payment_date.strftime("%Y/%m/%d"),
            "doc_number":     iss.doc_number,
            "project_name":   proj.name,
            "fiscal_year":    proj.fiscal_year,
            "organization":   iss.recipient_organization or iss.recipient_name,
            "description":    description,
            "amount":         int(payment.amount),
            "payment_method": payment.payment_method,
            "staff_name":     payment.staff_name,
        })
    return rows


def get_project_summary(session: Session,
                         fiscal_year: int | None = None) -> list[dict]:
    from app.services.project_service import get_project_progress_bulk

    q = session.query(Project).filter(Project.status.in_(["active", "closed"]))
    if fiscal_year:
        q = q.filter(Project.fiscal_year == fiscal_year)

    projects = q.order_by(Project.fiscal_year.desc(), Project.name).all()
    progress_map = get_project_progress_bulk(session, projects)
    # 名簿一覧と同じ集計を使う。全種別を合算すると、同じ会員の請求書と
    # 領収書が重複して計上され、請求総額が実際より大きくなる。
    amount_map = get_project_amount_summary_bulk(
        session, [proj.id for proj in projects])

    rows = []
    for proj in projects:
        p = progress_map[proj.id]
        amounts = amount_map[proj.id]
        total_amount = amounts["total"]
        paid_amount = amounts["paid"]
        rows.append({
            "fiscal_year":    proj.fiscal_year,
            "project_name":   proj.name,
            "project_type":   "名簿あり" if proj.project_type == "list" else "その場入力",
            "total":          p["total"],
            "invoice_issued": p["invoice_issued"],
            "receipt_issued": p["receipt_issued"],
            "pending":        p["pending"],
            "total_amount":   total_amount,
            "paid_amount":    paid_amount,
        })
    return rows


def get_issuance_ledger(session: Session, date_from: date,
                        date_to: date) -> list[dict]:
    """期間内に番号を使った全書類を番号順に返す（取消・欠番を含む）。

    現金との突合せと番号の確認用。期間は発行日（未発行は作成日）で絞る。
    出力されずに削除された書類は、操作ログから「欠番」として補う。
    """
    start = datetime.combine(date_from, time.min)
    end = datetime.combine(date_to, time.max)
    logs = (session.query(OperationLog)
            .filter(OperationLog.action == "発行取消")
            .order_by(OperationLog.created_at).all())

    approvals = approvals_by_number(session)
    rows = []
    for iss in session.query(Issuance).all():
        when = iss.issued_at or iss.created_at
        # 発行日を先の日付にした書類も、操作した日の期間で漏れないようにする
        in_range = any(d is not None and start <= d <= end
                       for d in (when, iss.created_at))
        if not iss.doc_number or not in_range:
            continue
        void = None
        if iss.status == "取消":
            void = next((l for l in reversed(logs)
                         if l.target_id == iss.id and iss.doc_number in l.detail), None)
        rows.append(_ledger_row(
            番号=iss.doc_number,
            種別="請求書" if iss.doc_type == "invoice" else "領収書",
            発行日=when.strftime("%Y/%m/%d"),
            作成日時=(iss.created_at.strftime("%Y/%m/%d %H:%M")
                  if iss.created_at else ""),
            状態=iss.status,
            宛先=iss.recipient_organization or iss.recipient_name or "",
            但し書き="、".join(l.item_name for l in iss.lines if l.item_name),
            金額=int(iss.amount),
            発行方法=iss.delivery_method or "",
            担当者=iss.staff_name or "",
            **_approval_columns(approvals.get(iss.doc_number)),
            取消日時=void.created_at.strftime("%Y/%m/%d %H:%M") if void else "",
            取消者=void.staff_name if void else "",
            取消理由=void.detail.partition("理由：")[2] if void else "",
        ))

    for log in logs:
        if "欠番" not in (log.detail or "") or not start <= log.created_at <= end:
            continue
        label, number = log.detail.split()[:2]
        rows.append(_ledger_row(
            番号=number, 種別=label, 状態="欠番",
            取消日時=log.created_at.strftime("%Y/%m/%d %H:%M"),
            取消者=log.staff_name or "", 取消理由="出力なしのため取消"))

    return sorted(rows, key=lambda r: r["番号"])


def _approval_columns(approval) -> dict:
    if approval is None:
        return {}
    return {"承認者": approval.approver_name,
            "承認日時": approval.decided_at.strftime("%Y/%m/%d %H:%M")}


LEDGER_HEADERS = ["番号", "種別", "発行日", "作成日時", "状態", "宛先", "但し書き",
                  "金額", "発行方法", "担当者",
                  "承認者", "承認日時", "取消日時", "取消者", "取消理由"]


def _ledger_row(**values) -> dict:
    return {key: values.get(key, "") for key in LEDGER_HEADERS}


def export_to_excel(rows: list[dict], headers: list[str],
                    output_path: str) -> str:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = openpyxl.Workbook()
    ws = wb.active
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1E40AF")
        cell.alignment = Alignment(horizontal="center")
    keys = list(rows[0].keys()) if rows else []
    for row_idx, row in enumerate(rows, 2):
        for col_idx, key in enumerate(keys, 1):
            ws.cell(row=row_idx, column=col_idx, value=row.get(key, ""))
    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    wb.save(output_path)
    return output_path
