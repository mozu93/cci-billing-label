# app/services/project_service.py
from sqlalchemy.orm import Session
from app.database.models import (
    Project, ProjectTemplate, ProjectMember, ProjectMemberItemSetting, Issuance,
)


def get_member_item_settings(session: Session, project_member_ids: list[int]) -> dict[tuple[int, int], ProjectMemberItemSetting]:
    if not project_member_ids:
        return {}
    rows = (session.query(ProjectMemberItemSetting)
            .filter(ProjectMemberItemSetting.project_member_id.in_(project_member_ids))
            .all())
    return {(row.project_member_id, row.item_template_id): row for row in rows}


def save_member_item_setting(session: Session, project_member_id: int,
                             item_template_id: int, *, quantity=None,
                             unit_price=None) -> ProjectMemberItemSetting:
    """名簿行設定を同時更新に安全なUPSERTで保存する。"""
    values = {
        "project_member_id": project_member_id,
        "item_template_id": item_template_id,
        "quantity": quantity,
        "unit_price": unit_price,
    }
    dialect = session.bind.dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        insert = None
    try:
        if insert is not None:
            stmt = insert(ProjectMemberItemSetting).values(**values)
            excluded = stmt.excluded
            stmt = stmt.on_conflict_do_update(
                index_elements=["project_member_id", "item_template_id"],
                set_={
                    "quantity": (excluded.quantity if quantity is not None
                                 else ProjectMemberItemSetting.quantity),
                    "unit_price": (excluded.unit_price if unit_price is not None
                                   else ProjectMemberItemSetting.unit_price),
                },
            )
            session.execute(stmt)
        else:
            row = (session.query(ProjectMemberItemSetting)
                   .filter_by(project_member_id=project_member_id,
                             item_template_id=item_template_id).first())
            if row is None:
                session.add(ProjectMemberItemSetting(**values))
            else:
                if quantity is not None:
                    row.quantity = quantity
                if unit_price is not None:
                    row.unit_price = unit_price
        session.commit()
    except Exception:
        session.rollback()
        raise
    return (session.query(ProjectMemberItemSetting)
            .filter_by(project_member_id=project_member_id,
                      item_template_id=item_template_id).one())


def create_project(session: Session, name: str, category_id: int,
                   fiscal_year: int, project_type: str,
                   notes: str = "",
                   company_settings_id: int | None = None,
                   bank_account_id: int | None = None,
                   seal_image_id: int | None = None) -> Project:
    proj = Project(
        name=name, category_id=category_id,
        fiscal_year=fiscal_year, project_type=project_type,
        status="active", notes=notes,
        company_settings_id=company_settings_id,
        bank_account_id=bank_account_id,
        seal_image_id=seal_image_id,
    )
    session.add(proj)
    session.commit()
    session.refresh(proj)
    return proj


def get_projects(session: Session, fiscal_year: int | None = None,
                 status: str | None = None) -> list[Project]:
    q = session.query(Project).filter(Project.project_type != "counter")
    if fiscal_year is not None:
        q = q.filter(Project.fiscal_year == fiscal_year)
    if status is not None:
        q = q.filter(Project.status == status)
    return q.order_by(Project.name).all()


def get_project_by_id(session: Session, project_id: int) -> Project | None:
    return session.get(Project, project_id)


def add_template_to_project(session: Session, project_id: int,
                             template_id: int,
                             unit_price_override: int | None = None,
                             tax_rate_override: int | None = None,
                             sort_order: int = 0,
                             default_quantity: int = 1) -> ProjectTemplate:
    pt = ProjectTemplate(
        project_id=project_id,
        item_template_id=template_id,
        sort_order=sort_order,
        unit_price_override=unit_price_override,
        tax_rate_override=tax_rate_override,
        default_quantity=default_quantity,
    )
    session.add(pt)
    session.commit()
    return pt


def remove_template_from_project(session: Session, project_id: int,
                                  template_id: int) -> None:
    pt = (session.query(ProjectTemplate)
          .filter_by(project_id=project_id, item_template_id=template_id)
          .first())
    if pt:
        session.delete(pt)
        session.commit()


def get_member_emails(session: Session,
                      project_member_ids) -> dict[int, str]:
    """名簿会員IDごとのメールアドレスを返す。未登録は空文字にする。"""
    pm_ids = list(project_member_ids)
    if not pm_ids:
        return {}
    pms = (session.query(ProjectMember)
           .filter(ProjectMember.id.in_(pm_ids))
           .all())
    return {pm.id: (pm.email or "").strip() for pm in pms}


def clear_project_templates(session: Session, project_id: int) -> None:
    """名簿に紐づく発行項目をすべて外す。保存時の入れ替えに使う。"""
    session.query(ProjectTemplate).filter_by(project_id=project_id).delete()
    session.commit()


def get_project_templates(session: Session, project_id: int) -> list[ProjectTemplate]:
    from sqlalchemy.orm import joinedload
    return (session.query(ProjectTemplate)
            .options(joinedload(ProjectTemplate.item_template))
            .filter_by(project_id=project_id)
            .order_by(ProjectTemplate.sort_order)
            .all())


def add_roster_entries(session: Session, project_id: int,
                       entries: list[dict]) -> list[ProjectMember]:
    base = session.query(ProjectMember).filter_by(project_id=project_id).count()
    pms = []
    for i, e in enumerate(entries):
        pm = ProjectMember(
            project_id=project_id,
            roster_no=e.get("roster_no", ""),
            member_number=e.get("member_number", ""),
            organization_name=e.get("organization_name", ""),
            organization_kana=e.get("organization_kana", ""),
            representative_name=e.get("representative_name", ""),
            representative_kana=e.get("representative_kana", ""),
            department=e.get("department", ""),
            postal_code=e.get("postal_code", ""),
            address=e.get("address", ""),
            address2=e.get("address2", ""),
            phone=e.get("phone", ""),
            email=e.get("email", ""),
            notes=e.get("notes", ""),
            sort_order=base + i,
        )
        session.add(pm)
        pms.append(pm)
    session.commit()
    return pms


def get_project_members(session: Session, project_id: int,
                        newest_first: bool = False) -> list[ProjectMember]:
    q = session.query(ProjectMember).filter_by(project_id=project_id)
    if newest_first:
        return q.order_by(ProjectMember.created_at.desc()).all()
    return q.order_by(ProjectMember.sort_order).all()


# 画面から編集できる名簿行の項目。ここに無いカラムは更新させない。
EDITABLE_MEMBER_FIELDS = frozenset({
    "roster_no", "member_number",
    "organization_name", "organization_kana",
    "representative_name", "representative_kana",
    "department", "postal_code", "address", "address2",
    "phone", "email",
})


def get_project_members_by_ids(session: Session,
                               project_member_ids) -> dict[int, ProjectMember]:
    """名簿会員IDごとの ProjectMember をまとめて取得する（入金管理のN+1解消用）。"""
    pm_ids = list(project_member_ids)
    if not pm_ids:
        return {}
    members = (session.query(ProjectMember)
              .filter(ProjectMember.id.in_(pm_ids))
              .all())
    return {m.id: m for m in members}


def get_project_member(session: Session,
                       project_member_id: int) -> ProjectMember | None:
    return session.get(ProjectMember, project_member_id)


def update_project_member_fields(session: Session, project_member_id: int,
                                 values: dict) -> ProjectMember | None:
    """名簿行の項目を更新する。

    画面の列定義から渡されるため、更新してよい項目かを必ず確認する。
    """
    unknown = set(values) - EDITABLE_MEMBER_FIELDS
    if unknown:
        raise ValueError(f"更新できない項目です: {sorted(unknown)}")
    pm = session.get(ProjectMember, project_member_id)
    if pm is None:
        return None
    for key, value in values.items():
        setattr(pm, key, value)
    session.commit()
    return pm


def members_with_issuances(session: Session, project_member_ids: list[int]) -> list[int]:
    """発行済みの書類（請求書・領収書）がある名簿行のIDを返す（渡した順）。"""
    if not project_member_ids:
        return []
    found = {pm_id for (pm_id,) in
             session.query(Issuance.project_member_id)
             .filter(Issuance.project_member_id.in_(project_member_ids))
             .distinct()}
    return [i for i in project_member_ids if i in found]


def remove_member_from_project(session: Session, project_member_id: int) -> None:
    """名簿行を削除する。発行済みの書類がある行は削除しない（ValueError）。

    削除すると書類が存在しない行を指したままになり、PostgreSQL では外部キー制約で
    削除自体が失敗する。参加をやめた人は「参加キャンセル」で対象から外す。"""
    if members_with_issuances(session, [project_member_id]):
        raise ValueError("発行済みの請求書・領収書がある名簿行は削除できません。")
    pm = session.get(ProjectMember, project_member_id)
    if pm:
        session.query(ProjectMemberItemSetting).filter_by(
            project_member_id=project_member_id).delete(
                synchronize_session=False)
        session.delete(pm)
        session.commit()


def set_project_members_cancelled(session: Session, project_member_ids: list[int],
                                  cancelled: bool) -> None:
    """名簿参加者をキャンセル／復帰にする。

    発行済み書類は証憑として残し、名簿側の状態だけを変更する。
    """
    if not project_member_ids:
        return
    (session.query(ProjectMember)
     .filter(ProjectMember.id.in_(project_member_ids))
     .update({ProjectMember.is_cancelled: cancelled}, synchronize_session=False))
    session.commit()


def get_project_progress_bulk(session: Session, projects: list) -> dict[int, dict]:
    """複数名簿の進捗をまとめて取得する（名簿一覧・レポート画面のN+1解消用）。

    名簿数ぶん get_project_progress() を呼ぶと名簿数に比例して問い合わせが
    増えるため、名簿を持つプロジェクトは一括クエリでまとめる。会員名簿を
    持たない（窓口/フリー発行）プロジェクトは元々件数が少ないので、
    従来どおり個別に計算する。
    """
    result: dict[int, dict] = {}
    list_projects = [p for p in projects if p.project_type != "counter"]
    for p in projects:
        if p.project_type == "counter":
            result[p.id] = get_project_progress(session, p.id)
    if not list_projects:
        return result

    list_ids = [p.id for p in list_projects]
    members = (session.query(ProjectMember)
              .filter(ProjectMember.project_id.in_(list_ids),
                      ProjectMember.is_cancelled.is_(False))
              .all())
    pm_project = {m.id: m.project_id for m in members}
    totals: dict[int, int] = {}
    for m in members:
        totals[m.project_id] = totals.get(m.project_id, 0) + 1

    pm_has_invoice: dict[int, set] = {}
    pm_has_receipt: dict[int, set] = {}
    paid_counts: dict[int, int] = {}
    pm_ids = list(pm_project.keys())
    if pm_ids:
        rows = (session.query(Issuance.project_member_id, Issuance.doc_type, Issuance.status)
                .filter(Issuance.project_member_id.in_(pm_ids),
                        Issuance.status.in_(["発行済み", "支払済み"]))
                .all())
        for pm_id, doc_type, _status in rows:
            pid = pm_project[pm_id]
            if doc_type == "receipt":
                pm_has_receipt.setdefault(pid, set()).add(pm_id)
            elif doc_type == "invoice":
                pm_has_invoice.setdefault(pid, set()).add(pm_id)
        paid_pm_ids = {row[0] for row in
                      session.query(Issuance.project_member_id)
                      .filter(Issuance.project_member_id.in_(pm_ids),
                              Issuance.status == "支払済み").all()}
        for pm_id in paid_pm_ids:
            pid = pm_project[pm_id]
            paid_counts[pid] = paid_counts.get(pid, 0) + 1

    for p in list_projects:
        total = totals.get(p.id, 0)
        invoice_set = pm_has_invoice.get(p.id, set())
        receipt_set = pm_has_receipt.get(p.id, set())
        issued = len(invoice_set | receipt_set)
        result[p.id] = {
            "total": total, "issued": issued, "paid": paid_counts.get(p.id, 0),
            "invoice_issued": len(invoice_set), "receipt_issued": len(receipt_set),
            "pending": total - issued,
        }
    return result


def get_project_progress(session: Session, project_id: int) -> dict:
    members = [m for m in get_project_members(session, project_id)
               if not m.is_cancelled]
    total = len(members)
    pm_ids = [pm.id for pm in members]
    if not pm_ids:
        # 会員名簿を持たない（窓口/フリー発行など）プロジェクトは発行単位で集計
        rows = session.query(Issuance.doc_type, Issuance.status)\
            .filter(Issuance.project_id == project_id).all()
        total = len(rows)
        invoice_issued = sum(1 for dt, s in rows
                             if dt == "invoice" and s in ("発行済み", "支払済み"))
        receipt_issued = sum(1 for dt, s in rows
                             if dt == "receipt" and s in ("発行済み", "支払済み"))
        issued = sum(1 for _, s in rows if s in ("発行済み", "支払済み"))
        paid = sum(1 for _, s in rows if s == "支払済み")
        return {"total": total, "issued": issued, "paid": paid,
                "invoice_issued": invoice_issued, "receipt_issued": receipt_issued,
                "pending": total - issued}

    # 各会員について領収書・請求書の発行状況を判定
    issued_rows = session.query(Issuance.project_member_id, Issuance.doc_type)\
        .filter(
            Issuance.project_member_id.in_(pm_ids),
            Issuance.status.in_(["発行済み", "支払済み"])
        ).all()

    paid_pms = set(
        row[0] for row in
        session.query(Issuance.project_member_id)
        .filter(
            Issuance.project_member_id.in_(pm_ids),
            Issuance.status == "支払済み"
        ).all()
    )

    pm_has_receipt = set()
    pm_has_invoice = set()
    for pm_id, doc_type in issued_rows:
        if doc_type == "receipt":
            pm_has_receipt.add(pm_id)
        elif doc_type == "invoice":
            pm_has_invoice.add(pm_id)

    receipt_issued = len(pm_has_receipt)
    # 領収書も出ている会員を除くと、請求書を出した実数と食い違うため除かない。
    # 同じ会員が両方に計上されるので、種別ごとの合計は total と一致しない。
    invoice_issued = len(pm_has_invoice)
    issued = len(pm_has_invoice | pm_has_receipt)
    paid = len(paid_pms)
    return {"total": total, "issued": issued, "paid": paid,
            "invoice_issued": invoice_issued, "receipt_issued": receipt_issued,
            "pending": total - issued}
