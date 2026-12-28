# app/services/approval_service.py
"""発行の承認。担当者が依頼し、担当所属長（本人以外）が承認する。

承認は発行1回ぶん。内容（content）の指紋を持つので、承認後に内容を変えると使えない。
"""
import hashlib
import html
import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.database.models import IssuanceApproval, OperationLog, Staff
from app.services.staff_service import verify_password

PENDING, APPROVED, REJECTED, USED = "承認待ち", "承認済み", "差し戻し", "発行済み"


def _dump(content: dict) -> str:
    return json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)


def fingerprint(content: dict) -> str:
    return hashlib.sha256(_dump(content).encode("utf-8")).hexdigest()


def approvers_for(session: Session, requester_id: int | None) -> list[Staff]:
    """依頼者を承認できる人。担当所属長のうち、有効で所属長の、本人以外。"""
    requester = session.get(Staff, requester_id) if requester_id else None
    if requester is None or not requester.is_active:
        return []
    result: list[Staff] = []
    for staff_id in (requester.supervisor_id, requester.supervisor2_id):
        boss = session.get(Staff, staff_id) if staff_id else None
        if (boss is not None and boss.is_active and boss.is_department_head
                and boss.id != requester.id and boss not in result):
            result.append(boss)
    return result


def _log(session: Session, staff: Staff, action: str, approval, note: str = ""):
    first_line = approval.summary.split("\n")[0]
    session.add(OperationLog(
        staff_id=staff.id, staff_name=staff.name, action=action,
        target_type="approval", target_id=approval.id,
        detail=f"依頼者：{approval.requester_name}　{first_line}"
               + (f"　{note}" if note else "")))


def _find(session: Session, requester_id: int, digest: str, status: str):
    return (session.query(IssuanceApproval)
            .filter_by(requester_id=requester_id, fingerprint=digest, status=status)
            .order_by(IssuanceApproval.id)
            .first())


def find_approved(session: Session, requester_id: int,
                  content: dict) -> IssuanceApproval | None:
    return _find(session, requester_id, fingerprint(content), APPROVED)


def _pending(session: Session, requester_id: int, kind: str,
             content: dict, summary: str) -> tuple[IssuanceApproval, bool]:
    """同じ内容の承認待ちがあれば使い回す。(依頼, 新しく作ったか) を返す。"""
    digest = fingerprint(content)
    found = _find(session, requester_id, digest, PENDING)
    if found:
        return found, False
    requester = session.get(Staff, requester_id)
    approval = IssuanceApproval(
        requester_id=requester_id, requester_name=requester.name, kind=kind,
        content=_dump(content), fingerprint=digest, summary=summary,
        status=PENDING)
    session.add(approval)
    session.flush()
    return approval, True


def request_approval(session: Session, requester_id: int, kind: str,
                     content: dict, summary: str) -> IssuanceApproval:
    """所属長が自分のPCで承認するための依頼を残す。"""
    if not approvers_for(session, requester_id):
        raise ValueError("承認できる担当所属長が設定されていません。")
    approval, created = _pending(session, requester_id, kind, content, summary)
    if created:
        _log(session, session.get(Staff, requester_id), "承認依頼", approval)
    session.commit()
    return approval


def approve_in_person(session: Session, requester_id: int, kind: str,
                      content: dict, summary: str,
                      approver_id: int, password: str) -> IssuanceApproval:
    """依頼者の端末で、所属長がパスワードを入力して承認する。"""
    approver = next((a for a in approvers_for(session, requester_id)
                     if a.id == approver_id), None)
    if approver is None:
        raise ValueError("この担当者の承認はできません。")
    if not approver.password_hash:
        raise ValueError(
            f"{approver.name}さんはパスワードが未設定です。"
            "一度ログインして設定してください。")
    if not verify_password(session, approver.id, password):
        raise ValueError("パスワードが違います。")
    approval, _ = _pending(session, requester_id, kind, content, summary)
    _mark_decided(session, approval, approver, APPROVED, "", "この場で承認")
    session.commit()
    return approval


def _mark_decided(session, approval, approver, status, comment, note):
    approval.status = status
    approval.approver_id = approver.id
    approval.approver_name = approver.name
    approval.comment = comment
    approval.decided_at = datetime.now()
    _log(session, approver, "承認" if status == APPROVED else "差し戻し",
         approval, note)


def request_mail(session: Session,
                 approval_id: int) -> tuple[list[str], str, str]:
    """承認依頼を知らせるメールの (宛先, 件名, 本文HTML)。宛先は承認できる人全員。"""
    approval = session.get(IssuanceApproval, approval_id)
    recipients: list[str] = []
    for approver in approvers_for(session, approval.requester_id):
        email = (approver.email or "").strip()
        if email and email not in recipients:
            recipients.append(email)
    first_line = approval.summary.split("\n")[0]
    subject = f"[承認依頼] {approval.requester_name}：{first_line}"
    body = (
        f"<p><b>{html.escape(approval.requester_name)}</b> から"
        "発行の承認依頼が届いています。</p>"
        f"<p>{html.escape(approval.summary).replace(chr(10), '<br>')}</p>"
        "<p style='color:#555; font-size:12px;'>"
        "アプリの画面下「承認待ち」から、承認または差し戻しをしてください。</p>"
    )
    return recipients, subject, body


def decide(session: Session, approval_id: int, approver_id: int,
           approve: bool, comment: str = "") -> None:
    """所属長が自分のPCで、承認または差し戻しをする。"""
    approval = session.get(IssuanceApproval, approval_id)
    if approval is None or approval.status != PENDING:
        raise ValueError("この依頼はすでに処理されています。")
    approver = next((a for a in approvers_for(session, approval.requester_id)
                     if a.id == approver_id), None)
    if approver is None:
        raise ValueError("この依頼は承認できません。")
    comment = (comment or "").strip()
    if not approve and not comment:
        raise ValueError("差し戻しの理由を入力してください。")
    _mark_decided(session, approval, approver,
                  APPROVED if approve else REJECTED, comment, comment)
    session.commit()


def claim(session: Session, approval_id: int) -> bool:
    """承認を使う。承認済みのものを1回だけ使える（二重発行を防ぐ）。"""
    count = (session.query(IssuanceApproval)
             .filter_by(id=approval_id, status=APPROVED)
             .update({"status": USED, "used_at": datetime.now()}))
    session.commit()
    return count == 1


def approver_name_of(session: Session, approval_id: int) -> str:
    approval = session.get(IssuanceApproval, approval_id)
    return (approval.approver_name or "") if approval else ""


def finish(session: Session, approval_id: int, doc_numbers: list[str]) -> None:
    """発行した番号を残す。何も発行しなかったら、承認を使える状態に戻す。"""
    approval = session.get(IssuanceApproval, approval_id)
    if approval is None:
        return
    if doc_numbers:
        approval.doc_numbers = " ".join(doc_numbers)
    else:
        approval.status, approval.used_at = APPROVED, None
    session.commit()


def pending_for(session: Session, approver_id: int | None) -> list[IssuanceApproval]:
    rows = (session.query(IssuanceApproval)
            .filter_by(status=PENDING)
            .order_by(IssuanceApproval.id).all())
    return [r for r in rows
            if any(a.id == approver_id
                   for a in approvers_for(session, r.requester_id))]


def requests_of(session: Session, requester_id: int | None,
                limit: int = 50) -> list[IssuanceApproval]:
    return (session.query(IssuanceApproval)
            .filter_by(requester_id=requester_id)
            .order_by(IssuanceApproval.id.desc())
            .limit(limit).all())


def load_content(approval: IssuanceApproval) -> dict:
    return json.loads(approval.content)


def approvals_by_number(session: Session) -> dict[str, IssuanceApproval]:
    """発行番号 → その発行の承認。発行一覧に承認者を出すために使う。"""
    result = {}
    for approval in (session.query(IssuanceApproval)
                     .filter_by(status=USED).order_by(IssuanceApproval.id)):
        for number in (approval.doc_numbers or "").split():
            result[number] = approval
    return result
