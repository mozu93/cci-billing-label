# tests/test_approval_ui.py
"""発行ボタンは承認を取ってから発行する。"""
import pytest
from PyQt6.QtWidgets import QDialog, QInputDialog, QMessageBox

from app.database.models import CompanySettings, Issuance, IssuanceApproval
from app.services import approval_service
from app.services.staff_service import create_staff, set_password
from app.ui import approval_flow, m365_mail_worker
from app.utils import app_config, current_user

pytestmark = pytest.mark.real_permissions


def _session():
    from app.database.connection import get_session
    return get_session()


def _count(model):
    s = _session()
    try:
        return s.query(model).count()
    finally:
        s.close()


@pytest.fixture
def setup(qtbot, memory_db, monkeypatch):
    from app.services import print_service
    from app.utils import pdf_helpers
    s = _session()
    s.add(CompanySettings(name="テスト会議所"))
    boss = create_staff(s, "課長", is_department_head=True, email="k@example.com")
    boss_id = boss.id
    set_password(s, boss_id, "password-1")
    clerk_id = create_staff(s, "職員", supervisor_id=boss_id).id
    s.commit()
    s.close()
    current_user.set_current(clerk_id, "職員")
    # 実際のメールは送らない
    sent = []
    monkeypatch.setattr(app_config, "get_m365_client_id", lambda: "client")
    monkeypatch.setattr(app_config, "get_m365_tenant_id", lambda: "tenant")
    monkeypatch.setattr(m365_mail_worker.M365MailWorker, "run",
                        lambda self: sent.append((self._to, self._subject)))
    monkeypatch.setattr(print_service, "open_pdf", lambda *a: True)
    monkeypatch.setattr(pdf_helpers, "generate_and_open", lambda *a, **k: "x.pdf")
    monkeypatch.setattr(pdf_helpers, "merge_and_open", lambda *a, **k: None)
    for name in ("warning", "information", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, **k: None)
    yield {"boss": boss_id, "clerk": clerk_id, "sent": sent}
    current_user.set_current(None, "")


def _widget(qtbot, **kwargs):
    from app.ui.issuance_counter import IssuanceCounterWidget
    w = IssuanceCounterWidget("receipt", simplified=True, **kwargs)
    qtbot.addWidget(w)
    w._reload_master()
    w._reload_issuer_combo()
    return w


def _fill(w):
    w._rows[0].tmpl_combo.setEditText("参加費")
    w._rows[0].price_edit.setText("3000")
    w._count_spin.setValue(2)


def _answer(monkeypatch, action):
    """承認ダイアログでの操作を差し替える。"""
    shown = []

    def _exec(dialog):
        shown.append(dialog._summary)
        action(dialog)
        return dialog.result()

    monkeypatch.setattr(approval_flow.ApprovalRequestDialog, "exec", _exec)
    return shown


def test_cancel_issues_nothing(qtbot, setup, monkeypatch):
    w = _widget(qtbot)
    _fill(w)
    _answer(monkeypatch, lambda d: d.reject())
    w._issue()
    assert (_count(Issuance), _count(IssuanceApproval)) == (0, 0)


def test_in_person_approval_issues(qtbot, setup, monkeypatch):
    w = _widget(qtbot)
    _fill(w)

    def _approve(dialog):
        dialog._password.setText("password-1")
        dialog._approve_here()

    shown = _answer(monkeypatch, _approve)
    w._issue()

    assert "¥3,000 × 2枚" in shown[0]
    assert _count(Issuance) == 2
    s = _session()
    record = s.query(IssuanceApproval).one()
    assert (record.status, record.approver_name) == ("発行済み", "課長")
    assert len(record.doc_numbers.split()) == 2
    s.close()


def test_remote_approval_can_be_recalled_and_issued(qtbot, setup, monkeypatch):
    w = _widget(qtbot)
    _fill(w)
    _answer(monkeypatch, lambda d: d._request())
    w._issue()
    assert _count(Issuance) == 0
    [(to, subject)] = setup["sent"]
    assert to == ["k@example.com"]
    assert "[承認依頼] 職員" in subject and "¥3,000" in subject

    s = _session()
    request = approval_service.pending_for(s, setup["boss"])[0]
    approval_service.decide(s, request.id, setup["boss"], True)
    s.close()

    # アプリを開き直しても、依頼を呼び出せば承認がそのまま使える
    again = _widget(qtbot)
    monkeypatch.setattr(QInputDialog, "getItem",
                        lambda *a, **k: (a[3][0], True))
    again._recall_request()
    monkeypatch.setattr(approval_flow.ApprovalRequestDialog, "exec",
                        lambda d: pytest.fail("承認済みなのに再び聞いている"))
    again._issue()
    assert _count(Issuance) == 2


def test_status_button_dialog_approves(qtbot, setup, monkeypatch):
    from app.ui.approvals_dialog import ApprovalsDialog
    s = _session()
    approval_service.request_approval(s, setup["clerk"], "counter", {"a": 1}, "領収書")
    s.close()
    current_user.set_current(setup["boss"], "課長")
    dialog = ApprovalsDialog()
    qtbot.addWidget(dialog)
    dialog._btn_approve.click()
    assert dialog._pending.rowCount() == 0
    s = _session()
    assert s.query(IssuanceApproval).one().status == "承認済み"
    s.close()


@pytest.mark.parametrize("doc_type,simplified", [
    ("invoice", False), ("receipt", False), ("receipt", True)])
def test_recalled_content_is_identical(qtbot, setup, doc_type, simplified):
    """呼び出した内容が依頼時と少しでも違うと、承認が使えなくなる。"""
    from app.database.models import Category, ItemTemplate
    from app.ui.issuance_counter import IssuanceCounterWidget
    s = _session()
    category = Category(name="会費")
    s.add(category)
    s.flush()
    s.add(ItemTemplate(category_id=category.id, name="年会費", unit="式",
                       unit_price=12000, tax_rate=10))
    s.commit()
    s.close()

    def _make():
        w = IssuanceCounterWidget(doc_type, simplified=simplified)
        qtbot.addWidget(w)
        w._reload_master()
        w._reload_issuer_combo()
        return w

    w = _make()
    w._org_name.setText("○○商店")
    w._rep_name_edit.setText("山田")
    combo = w._rows[0].tmpl_combo
    combo.setCurrentIndex(1)
    combo.setEditText("年会費（追加分）")
    w._add_row()
    w._rows[1].tmpl_combo.setEditText("手数料")
    w._rows[1].price_edit.setText("500")
    if doc_type == "invoice":
        w._window_envelope_chk.setChecked(True)
        w._postal_code_edit.setText("100-0001")
        w._address1_edit.setText("東京都千代田区")
    content = w._approval_content(w._issuable_lines())

    again = _make()
    again._restore_content(content)
    assert again._approval_content(again._issuable_lines()) == content


@pytest.mark.parametrize("client_id,fail,expected", [
    ("", False, "未設定"), ("client", True, "送信できませんでした"),
    ("client", False, "メールを送りました")])
def test_request_mail_result_is_told(qtbot, setup, monkeypatch,
                                     client_id, fail, expected):
    monkeypatch.setattr(app_config, "get_m365_client_id", lambda: client_id)
    if fail:
        monkeypatch.setattr(m365_mail_worker.M365MailWorker, "run",
                            lambda self: self.failed.emit("通信エラー"))
    s = _session()
    request_id = approval_service.request_approval(
        s, setup["clerk"], "counter", {"a": 1}, "領収書").id
    s.close()
    assert expected in approval_flow.send_request_mail(None, request_id)
