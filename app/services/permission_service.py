# app/services/permission_service.py
"""職員ごとの操作権限。

画面の表示は古くなることがあるので、操作の直前にDBの最新の値で判定する。
"""
from sqlalchemy.orm import Session
from app.database.models import Staff
from app.services.approval_service import approvers_for


def _active_staff(session: Session, staff_id: int | None) -> Staff | None:
    staff = session.get(Staff, staff_id) if staff_id is not None else None
    return staff if staff is not None and staff.is_active else None


def can_issue(session: Session, staff_id: int | None) -> bool:
    """発行できるのは、承認できる担当所属長（本人以外）がいる人。"""
    return bool(approvers_for(session, staff_id))


def can_void(session: Session, staff_id: int | None) -> bool:
    """領収書の取消ができるのは管理者だけ。"""
    staff = _active_staff(session, staff_id)
    return bool(staff and staff.is_admin)
