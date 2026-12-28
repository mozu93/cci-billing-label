# tests/test_invoice_date_notes.py
"""請求日（発行日）の指定・備考欄・操作ログの承認者。"""
from datetime import date, datetime, timedelta

import pytest
from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import QFileDialog, QMessageBox
from pypdf import PdfReader

FUTURE = date.today() + timedelta(days=40)


def _qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def _rows(model):
    from app.database.connection import get_session
    s = get_session()
    try:
        return s.query(model).order_by(model.id).all()
    finally:
        s.close()


@pytest.fixture
def env(qtbot, memory_db, monkeypatch):
    import app.utils.app_config as app_config
    import app.utils.pdf_helpers as pdf_helpers
    from app.database.connection import get_session
    from app.database.models import CompanySettings
    from app.ui import approval_flow

    s = get_session()
    s.add(CompanySettings(name="発行元", is_default=True))
    s.commit()
    s.close()
    monkeypatch.setattr(app_config, "get_config", lambda: {})
    monkeypatch.setattr(app_config, "save_config", lambda cfg: None)
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a, **k: ("C:/print/INV.pdf", ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "C:/print")
    monkeypatch.setattr(pdf_helpers, "generate_and_open",
                        lambda iss, session, **k: k.get("save_path") or "x.pdf")
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: pytest.fail(a[2]))

    contents = []

    class _Ticket:
        approver_name = "所属長太郎"

        def finish(self, numbers):
            pass

    monkeypatch.setattr(approval_flow, "obtain_approval",
                        lambda parent, kind, content, summary:
                        contents.append((content, summary)) or _Ticket())
    return contents


@pytest.fixture
def counter(env, qtbot):
    from app.ui.issuance_counter import IssuanceCounterWidget
    w = IssuanceCounterWidget(doc_type="invoice")
    qtbot.addWidget(w)
    w._reload_master()
    w._delivery.setCurrentText("印刷")
    w._org_name.setText("○○商店")
    w._rows[0].tmpl_combo.setEditText("年会費")
    w._rows[0].price_edit.setText("10000")
    return w


def test_counter_issues_with_chosen_date_and_notes(counter, env):
    from app.database.models import Issuance, OperationLog
    counter._invoice_date.setDate(_qdate(FUTURE))
    counter._notes_edit.setPlainText("ご来所時にお支払いください。")
    counter._issue()

    iss = _rows(Issuance)[0]
    assert iss.issued_at.date() == FUTURE
    assert iss.notes == "ご来所時にお支払いください。"
    log = _rows(OperationLog)[-1]
    assert log.created_at.date() == date.today()   # ログは操作した日
    assert f"発行日：{FUTURE:%Y/%m/%d}" in log.detail
    assert "承認者：所属長太郎" in log.detail
    content, summary = env[0]
    assert content["fields"]["issue_date"] == FUTURE.isoformat()
    assert "ご来所時にお支払いください。" in summary


def test_default_date_and_notes_stay_out_of_approval(counter, env):
    """承認の翌日に発行しても、内容が一致するように。"""
    counter._issue()
    fields = env[0][0]["fields"]
    assert "issue_date" not in fields and "notes" not in fields


def test_due_date_follows_issue_date_until_edited(counter):
    from app.ui.invoice_options_dialog import _next_month_end
    counter._invoice_date.setDate(_qdate(FUTURE))
    assert counter._due_date.date().toPyDate() == _next_month_end(FUTURE)
    counter._due_date.setDate(QDate(2031, 1, 15))
    counter._invoice_date.setDate(_qdate(date.today()))
    assert counter._due_date.date().toPyDate() == date(2031, 1, 15)


def test_counter_edit_keeps_date_and_notes(counter, env, qtbot):
    from app.database.models import Issuance
    from app.ui.issuance_counter import IssuanceCounterWidget
    counter._invoice_date.setDate(_qdate(FUTURE))
    counter._notes_edit.setPlainText("メモ")
    counter._issue()
    edit = IssuanceCounterWidget(doc_type="invoice",
                                 edit_issuance_id=_rows(Issuance)[0].id)
    qtbot.addWidget(edit)
    edit.show()   # 読み込みは表示のとき
    assert edit._invoice_date.date().toPyDate() == FUTURE
    assert edit._notes_edit.toPlainText() == "メモ"


@pytest.fixture
def batch(env, qtbot):
    from app.database.connection import get_session
    from app.services.project_service import add_roster_entries, create_project
    from app.ui.issuance_from_project import IssuanceFromProjectWidget
    s = get_session()
    proj = create_project(s, "視察研修会", None, 2026, "list")
    proj.notes = "名簿の備考"
    s.commit()
    add_roster_entries(s, proj.id, [{"organization_name": "○○商店"}])
    s.close()
    w = IssuanceFromProjectWidget("invoice")
    qtbot.addWidget(w)
    w._proj_combo.setCurrentIndex(w._proj_combo.findText("視察研修会"))
    w._delivery_combo.setCurrentText("印刷")
    return w


def _issue_batch(w):
    # 発行済みの行は一覧の絞り込みで隠れることがあるので、行の情報はDBから組む
    from app.database.models import Issuance, ProjectMember
    issued = _rows(Issuance)
    data = (_rows(ProjectMember)[0].id, issued[0].id if issued else None, None)
    errors, _ = w._issue_with_approval([(0, data)])
    assert errors == []


def test_batch_prefills_project_notes(batch):
    from app.database.models import Issuance
    assert batch._notes_edit.toPlainText() == "名簿の備考"
    _issue_batch(batch)
    assert _rows(Issuance)[0].notes is None   # 触らなければ名簿の備考を印字


def test_batch_issue_date_and_redate(batch, monkeypatch, env):
    from app.database.models import Issuance, OperationLog
    batch._issued_date.setDate(_qdate(FUTURE))
    batch._notes_edit.setPlainText("個別の備考")
    _issue_batch(batch)
    iss = _rows(Issuance)[0]
    assert (iss.issued_at.date(), iss.notes) == (FUTURE, "個別の備考")
    assert "承認者：所属長太郎" in _rows(OperationLog)[-1].detail

    later = FUTURE + timedelta(days=1)
    batch._issued_date.setDate(_qdate(later))
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.No)
    _issue_batch(batch)
    assert _rows(Issuance)[0].issued_at.date() == FUTURE

    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    _issue_batch(batch)
    assert _rows(Issuance)[0].issued_at.date() == later
    log = _rows(OperationLog)[-1]
    assert log.action == "内容修正"
    assert f"→{later:%Y/%m/%d}" in log.detail


def test_dialog_asks_issue_date_for_invoice(qtbot):
    from app.ui.batch_issue_confirm_dialog import BatchIssueConfirmDialog
    dlg = BatchIssueConfirmDialog(
        None, count=1, doc_type="invoice", delivery="印刷",
        doc_date=date(2026, 11, 30), issue_date=date(2026, 10, 5))
    qtbot.addWidget(dlg)
    dlg._issue_edit.setDate(QDate(2026, 12, 3))
    assert dlg.issue_date() == date(2026, 12, 3)
    assert dlg.doc_date() == date(2027, 1, 31)


@pytest.mark.parametrize("notes, expected, absent", [
    (None, "振込手数料", None),
    ("一行目 <至急>\n二行目", "二行目", "振込手数料"),
    ("", None, "備考"),
])
def test_pdf_notes(tmp_path, notes, expected, absent):
    from app.database.models import CompanySettings
    from app.services.issuance_service import build_preview_issuance
    from app.services.pdf.invoice_pdf import generate_invoice_pdf
    line = {"item_name": "年会費", "quantity": 1, "unit": "式",
            "unit_price": 1000, "tax_rate": 10}
    iss = build_preview_issuance([line], "invoice", notes=notes,
                                 issued_at=datetime(2027, 1, 10))
    path = str(tmp_path / "n.pdf")
    generate_invoice_pdf(iss, CompanySettings(name="発行元"), path)
    text = PdfReader(path).pages[0].extract_text()
    assert "2027年1月10日" in text
    if expected:
        assert expected in text
    if absent:
        assert absent not in text


def test_ledger_includes_future_dated_document(counter):
    from app.database.connection import get_session
    from app.services.report_service import get_issuance_ledger
    counter._invoice_date.setDate(_qdate(FUTURE))
    counter._issue()
    s = get_session()
    try:
        rows = get_issuance_ledger(s, date.today(), date.today())
    finally:
        s.close()
    assert [r["発行日"] for r in rows] == [f"{FUTURE:%Y/%m/%d}"]


def test_migration_adds_notes_column(tmp_path):
    from sqlalchemy import create_engine, text
    from app.database.connection import init_db
    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    init_db(url)
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(text("ALTER TABLE issuances DROP COLUMN notes"))
    init_db(url)
    with engine.connect() as c:
        cols = {r[1] for r in c.execute(text("PRAGMA table_info(issuances)"))}
    engine.dispose()
    assert "notes" in cols
