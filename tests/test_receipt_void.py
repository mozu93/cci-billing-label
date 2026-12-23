# tests/test_receipt_void.py
"""単発発行の領収書の取消（事前発行の余り・書き損じ）。"""
from datetime import date

import pytest
from PyQt6.QtWidgets import QInputDialog, QMessageBox

from app.database.models import Issuance, OperationLog, Payment
from app.services.issuance_service import (
    create_direct_issuance, issue_receipt_for_invoice, void_receipts,
    search_reissuable_issuances,
)
from app.services.report_service import get_payment_report

LINES = [{"item_template_id": None, "item_name": "セミナー参加費",
          "quantity": 1, "unit": "式", "unit_price": 3000, "tax_rate": 0.10}]


def _create(session, doc_type="receipt"):
    return create_direct_issuance(
        session, lines_data=LINES, recipient_organization="",
        recipient_name="", doc_type=doc_type, fiscal_year=2026, month=12)


def test_void_receipts_removes_payment_and_keeps_record(db_session):
    a, b, c = (_create(db_session) for _ in range(3))

    numbers = void_receipts(db_session, [a.id, b.id], "欠席", staff_name="担当")

    assert numbers == [a.doc_number, b.doc_number]
    assert [a.status, b.status, c.status] == ["取消", "取消", "支払済み"]
    assert [p.issuance_id for p in db_session.query(Payment)] == [c.id]
    assert [r["doc_number"] for r in get_payment_report(db_session)] == [c.doc_number]
    logs = db_session.query(OperationLog).filter_by(action="発行取消").all()
    assert [log.target_id for log in logs] == [a.id, b.id]
    assert "3,000" in logs[0].detail and "担当" == logs[0].staff_name
    assert logs[0].detail.endswith("理由：欠席")


def test_voided_receipt_number_is_not_reused(db_session):
    a = _create(db_session)
    void_receipts(db_session, [a.id], "欠席")
    assert _create(db_session).doc_number != a.doc_number


def test_voided_receipt_stays_in_list(db_session):
    a = _create(db_session)
    void_receipts(db_session, [a.id], "欠席")
    assert [i.id for i, _ in search_reissuable_issuances(db_session)] == [a.id]


@pytest.mark.parametrize("case", ["invoice", "from_invoice", "voided", "missing"])
def test_void_rejects_all_when_any_target_is_not_voidable(db_session, case):
    good = _create(db_session)
    if case == "invoice":
        bad_id = _create(db_session, "invoice").id
    elif case == "from_invoice":
        inv = _create(db_session, "invoice")
        bad_id = issue_receipt_for_invoice(db_session, inv.id, date(2026, 12, 23)).id
    elif case == "voided":
        bad = _create(db_session)
        void_receipts(db_session, [bad.id], "欠席")
        bad_id = bad.id
    else:
        bad_id = 9999
    payments = db_session.query(Payment).count()

    with pytest.raises(ValueError):
        void_receipts(db_session, [good.id, bad_id], "欠席")

    assert db_session.get(Issuance, good.id).status == "支払済み"
    assert db_session.query(Payment).count() == payments


# ── 修正・再発行タブ ─────────────────────────────────────────


def _setup_tab(qtbot, count=2):
    from app.database.connection import get_session
    from app.ui.reissue_tab import ReissueWidget
    session = get_session()
    try:
        ids = [_create(session).id for _ in range(count)]
    finally:
        session.close()
    w = ReissueWidget()
    qtbot.addWidget(w)
    w._year_combo.setCurrentIndex(0)
    return w, ids


def _check_all(w):
    from PyQt6.QtCore import Qt
    for r in range(w._table.rowCount()):
        w._table.item(r, 0).setCheckState(Qt.CheckState.Checked)


def _statuses():
    from app.database.connection import get_session
    session = get_session()
    try:
        return sorted(i.status for i in session.query(Issuance))
    finally:
        session.close()


def test_void_button_voids_checked_rows(qtbot, memory_db, monkeypatch):
    w, _ = _setup_tab(qtbot)
    _check_all(w)
    monkeypatch.setattr(QInputDialog, "getMultiLineText",
                        lambda *a, **k: ("欠席", True))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)

    w._btn_void.click()

    assert _statuses() == ["取消", "取消"]
    assert [w._table.item(r, 8).text() for r in range(2)] == ["取消", "取消"]


def test_void_button_does_nothing_when_declined(qtbot, memory_db, monkeypatch):
    w, _ = _setup_tab(qtbot)
    _check_all(w)
    monkeypatch.setattr(QInputDialog, "getMultiLineText",
                        lambda *a, **k: ("欠席", False))

    w._btn_void.click()

    assert _statuses() == ["支払済み", "支払済み"]


def test_voided_receipt_cannot_be_reissued(qtbot, memory_db, monkeypatch):
    from app.database.connection import get_session
    w, ids = _setup_tab(qtbot, count=1)
    session = get_session()
    try:
        void_receipts(session, ids, "欠席")
    finally:
        session.close()
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    from PyQt6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a, **k: pytest.fail("保存先を聞いてはいけない"))

    assert w._reissue_one(ids[0], "印刷") == "error"
    assert "取消" in shown[0]
