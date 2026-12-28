# app/services/operation_log_service.py
from datetime import date, datetime

from app.database.models import OperationLog
from app.utils import current_user


def add_log(session, action: str, target_type: str = "",
            target_id: int | None = None, detail: str = "") -> None:
    """操作ログを1件記録する（commitまで行う）。"""
    session.add(OperationLog(
        staff_id=current_user.get_id(),
        staff_name=current_user.get_name(),
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail,
    ))
    session.commit()


def add_logs(session, action: str, target_type: str,
             items: list[tuple[int | None, str]]) -> None:
    """同じ種類の操作ログを複数件まとめて記録する（commitは1回）。

    items は (target_id, detail) の並び。100件を1件ずつ commit すると、
    共有DBでは件数ぶんの往復で遅くなるため。"""
    for target_id, detail in items:
        session.add(OperationLog(
            staff_id=current_user.get_id(),
            staff_name=current_user.get_name(),
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
        ))
    session.commit()


def issue_detail_suffix(issued_on: date | None, approver_name: str = "") -> str:
    """発行の操作ログの末尾。ログの日時は操作した日時なので、書類の日付が
    違うときは発行日を、承認を取ったときは承認者を書き添える。"""
    text = ""
    if issued_on and issued_on != date.today():
        text += f"　発行日：{issued_on:%Y/%m/%d}"
    if approver_name:
        text += f"　承認者：{approver_name}"
    return text


def search_logs(session, from_dt: datetime, to_dt: datetime,
                action: str | None = None) -> list[OperationLog]:
    """期間と操作種別で操作ログを絞り込み、新しい順で返す。"""
    query = (session.query(OperationLog)
             .filter(OperationLog.created_at >= from_dt)
             .filter(OperationLog.created_at <= to_dt))
    if action:
        query = query.filter(OperationLog.action == action)
    return query.order_by(OperationLog.created_at.desc()).all()
