"""通常の領収書の「A4に4枚」オプション（単発・まとめて発行・再発行）。"""
import pytest
from pypdf import PdfReader
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFileDialog

A4_LANDSCAPE = (842, 595)


def _size(path):
    box = PdfReader(str(path)).pages[0].mediabox
    return round(float(box.width)), round(float(box.height))


def _text(path):
    return "".join(p.extract_text() for p in PdfReader(str(path)).pages)


@pytest.fixture
def config(monkeypatch):
    """開発機の設定ファイルを読み書きしない。"""
    import app.utils.app_config as app_config
    cfg: dict = {}
    monkeypatch.setattr(app_config, "get_config", lambda: cfg)
    monkeypatch.setattr(app_config, "save_config", lambda _cfg: None)
    return cfg


@pytest.fixture
def opened(monkeypatch):
    import app.services.print_service as print_service
    paths: list = []
    monkeypatch.setattr(print_service, "open_pdf", paths.append)
    return paths


def _company():
    from app.database.connection import get_session
    from app.database.models import CompanySettings
    s = get_session()
    s.add(CompanySettings(name="テスト商工会議所"))
    s.commit()
    s.close()


def _receipts(names, issued=True):
    """名簿と領収書データを作り、(名簿ID, 領収書IDの一覧) を返す。"""
    from app.database.connection import get_session
    from app.services.category_service import create_category
    from app.services.item_template_service import create_item_template
    from app.services.issuance_service import create_issuance_for_member, mark_as_issued
    from app.services.project_service import (
        add_roster_entries, add_template_to_project, create_project,
        get_project_members,
    )
    s = get_session()
    cat = create_category(s, "青年部")
    tmpl = create_item_template(s, cat.id, "会費", 5000, "式", 10, "invoice", "")
    proj = create_project(s, "会費", cat.id, 2026, "list")
    add_template_to_project(s, proj.id, tmpl.id)
    add_roster_entries(s, proj.id, [{"organization_name": n} for n in names])
    ids = []
    if issued:
        for pm in get_project_members(s, proj.id):
            iss = create_issuance_for_member(
                s, proj.id, pm.id, pm.organization_name, "", "receipt", 2026, 5)
            mark_as_issued(s, iss.id, None, "田中", "印刷")
            ids.append(iss.id)
    proj_id = proj.id
    s.close()
    return proj_id, ids


def test_generate_and_open_four_up(memory_db, opened, tmp_path):
    from app.database.connection import get_session
    from app.database.models import Issuance
    from app.utils.pdf_helpers import generate_and_open
    _company()
    _, ids = _receipts(["○○商事"])
    s = get_session()
    path = generate_and_open(s.get(Issuance, ids[0]), s, open_file=False,
                             save_path=str(tmp_path / "a.pdf"), receipt_a4=True)
    s.close()
    assert _size(path) == A4_LANDSCAPE
    assert "（控え）" in _text(path)


def test_counter_receipt_options(qtbot, memory_db, config):
    from app.ui.issuance_counter import IssuanceCounterWidget
    w = IssuanceCounterWidget("receipt")
    qtbot.addWidget(w)
    assert w._copy_chk.isChecked() and not w._a4_chk.isChecked()
    w._a4_chk.setChecked(True)
    assert w._receipt_print_opts() == {
        "receipt_include_copy": True, "receipt_a4": True}
    # メール添付は控えなし・1面で固定し、チェックは押せなくする
    w._delivery.setCurrentText("メール送付")
    assert not w._a4_chk.isEnabled() and not w._copy_chk.isEnabled()
    assert w._receipt_print_opts() == {
        "receipt_include_copy": False, "receipt_a4": False}


@pytest.mark.parametrize("include_copy, pages", [(True, 3), (False, 2)])
def test_batch_issue_packs_receipts_into_one_pdf(
        qtbot, memory_db, config, opened, monkeypatch, tmp_path,
        include_copy, pages):
    from app.database.connection import get_session
    from app.database.models import Issuance
    from app.ui.issuance_from_project import COL_CHK, IssuanceFromProjectWidget
    _company()
    names = [f"{n}商事" for n in "一二三四五"]
    proj_id, _ = _receipts(names, issued=False)
    w = IssuanceFromProjectWidget("receipt")
    qtbot.addWidget(w)
    w._proj_combo.setCurrentIndex(w._proj_combo.findData(proj_id))
    w._copy_chk.setChecked(include_copy)
    w._a4_chk.setChecked(True)
    assert not w._pdf_output_combo.isEnabled()
    for r in range(w._table.rowCount()):
        w._table.item(r, COL_CHK).setCheckState(Qt.CheckState.Checked)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: str(tmp_path)))
    errors, notify = w._do_issue_rows(w._checked_rows())
    assert errors == [] and len(notify) == 5
    files = list(tmp_path.glob("*.pdf"))
    assert len(files) == 1 and opened == [str(files[0])]
    assert _size(files[0]) == A4_LANDSCAPE
    assert len(PdfReader(str(files[0])).pages) == pages
    s = get_session()
    assert {i.pdf_path for i in s.query(Issuance)} == {str(files[0])}
    s.close()


def test_reissue_packs_receipts_into_one_pdf(
        qtbot, memory_db, config, opened, monkeypatch, tmp_path):
    from app.ui.reissue_tab import ReissueWidget
    _company()
    _, ids = _receipts(["○○商事", "△△工業"])
    tab = ReissueWidget()
    qtbot.addWidget(tab)
    tab._a4_chk.setChecked(True)
    tab._copy_chk.setChecked(False)
    monkeypatch.setattr(tab, "_target_ids", lambda: list(ids))
    asked: list = []

    def _save(*args, **kwargs):
        asked.append(1)
        return str(tmp_path / "re.pdf"), ""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(_save))
    tab._reissue()
    assert len(asked) == 1
    assert _size(tmp_path / "re.pdf") == A4_LANDSCAPE
    text = _text(tmp_path / "re.pdf")
    assert "○○商事" in text and "△△工業" in text and "（再発行）" in text
