# tests/test_permissions.py
"""発行は管理職、取消は管理者だけ。発行一覧は取消・欠番も出す。"""
from datetime import date, timedelta

import pytest
from PyQt6.QtWidgets import QInputDialog, QMessageBox

from app.database.models import Issuance
from app.services import permission_service
from app.services.issuance_service import (
    cancel_unoutput_issuance, create_direct_issuance, void_receipts,
)
from app.services.report_service import get_issuance_ledger
from app.services.staff_service import (
    create_staff, set_admin, update_staff,
)
from app.utils import current_user

pytestmark = pytest.mark.real_permissions

LINES = [{"item_template_id": None, "item_name": "参加費", "quantity": 1,
          "unit": "名", "unit_price": 3000, "tax_rate": 10}]


@pytest.fixture(autouse=True)
def _restore_user():
    yield
    current_user.set_current(None, "")


def _staff(session, name, head=False, admin=False):
    staff = create_staff(session, name, is_department_head=head,
                         email=f"{len(name)}@example.com" if head else "")
    if admin:
        set_admin(session, staff.id, True)
    return staff.id


def _create(session):
    return create_direct_issuance(
        session, lines_data=LINES, recipient_organization="",
        recipient_name="", doc_type="receipt", fiscal_year=2026, month=12,
        staff_name="課長")


def test_permissions_by_role(db_session):
    general = _staff(db_session, "一般")
    head = _staff(db_session, "課長", head=True)
    admin = _staff(db_session, "管理者", admin=True)
    boss = _staff(db_session, "担当所属長", head=True)
    member = create_staff(db_session, "担当者", supervisor_id=boss).id
    ids = [general, head, admin, None]
    # 発行は、承認してくれる担当所属長がいる人
    assert [permission_service.can_issue(db_session, i)
            for i in [*ids, member]] == [False, False, False, False, True]
    assert [permission_service.can_void(db_session, i) for i in ids] == [
        False, False, True, False]


def test_void_needs_admin_and_reason(db_session):
    admin = _staff(db_session, "管理者", admin=True)
    head = _staff(db_session, "課長", head=True)
    iss = _create(db_session)
    with pytest.raises(ValueError, match="管理者"):
        void_receipts(db_session, [iss.id], "欠席", staff_id=head)
    with pytest.raises(ValueError, match="理由"):
        void_receipts(db_session, [iss.id], "  ", staff_id=admin)
    assert iss.status == "支払済み"


def test_ledger_lists_voided_and_missing_numbers(db_session):
    admin = _staff(db_session, "管理者", admin=True)
    kept, voided, dropped = (_create(db_session) for _ in range(3))
    numbers = [kept.doc_number, voided.doc_number, dropped.doc_number]
    void_receipts(db_session, [voided.id], "欠席のため", staff_id=admin,
                  staff_name="管理者")
    cancel_unoutput_issuance(db_session, dropped)

    today = date.today()
    rows = get_issuance_ledger(db_session, today, today)

    assert [r["番号"] for r in rows] == numbers
    assert [r["状態"] for r in rows] == ["支払済み", "取消", "欠番"]
    assert rows[0]["担当者"] == "課長" and rows[0]["金額"] == 3000
    assert (rows[1]["取消者"], rows[1]["取消理由"]) == ("管理者", "欠席のため")
    yesterday = today - timedelta(days=1)
    assert get_issuance_ledger(db_session, yesterday, yesterday) == []


def _login(staff_name, with_boss=False, **roles):
    from app.database.connection import get_session
    session = get_session()
    staff_id = _staff(session, staff_name, **roles)
    if with_boss:
        boss = _staff(session, "担当所属長", head=True)
        update_staff(session, staff_id, staff_name, supervisor_id=boss)
    session.close()
    current_user.set_current(staff_id, staff_name, roles.get("admin", False))
    return staff_id


@pytest.mark.parametrize("with_boss", [False, True])
def test_issue_button_needs_an_approver(qtbot, memory_db, monkeypatch, with_boss):
    from app.database.connection import get_session
    from app.ui.issuance_counter import IssuanceCounterWidget
    _login("職員", with_boss=with_boss)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    w = IssuanceCounterWidget("receipt", simplified=True)
    qtbot.addWidget(w)
    w.show()
    assert w._btn_issue.isEnabled() == with_boss

    if not with_boss:
        w._issue()                      # ボタンを経由しなくても発行されない
        assert "担当所属長" in shown[0]
        session = get_session()
        assert session.query(Issuance).count() == 0
        session.close()


def test_reissue_needs_no_approval_and_void_is_admin_only(qtbot, memory_db):
    from app.ui.reissue_tab import ReissueWidget
    _login("管理者", admin=True)
    w = ReissueWidget()
    qtbot.addWidget(w)
    assert (w._btn_void.isEnabled(), w._btn_reissue.isEnabled()) == (True, True)
