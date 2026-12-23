# app/ui/staff_auth.py
"""画面側の権限確認。"""
from app.database.connection import get_session
from app.services import permission_service
from app.utils import current_user

ISSUE_DENIED = ("承認できる担当所属長が設定されていないため発行できません。"
                "管理者に設定を依頼してください。")
VOID_DENIED = "取消できるのは管理者だけです。"


def may_issue() -> bool:
    session = get_session()
    try:
        return permission_service.can_issue(session, current_user.get_id())
    finally:
        session.close()


def may_void() -> bool:
    session = get_session()
    try:
        return permission_service.can_void(session, current_user.get_id())
    finally:
        session.close()
