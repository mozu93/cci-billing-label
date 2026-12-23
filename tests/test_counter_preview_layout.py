# tests/test_counter_preview_layout.py
"""簡易インボイスのプレビューは、発行時と同じ用紙・控え・敬称・発行日になる。"""
import pytest
from PyQt6.QtCore import QDate
from pypdf import PdfReader


def _preview(qtbot, monkeypatch, tmp_path, *, a4, copy, count):
    from app.database.connection import get_session
    from app.database.models import CompanySettings, Issuance
    from app.services import print_service
    from app.ui.issuance_counter import IssuanceCounterWidget
    from app.utils import pdf_helpers

    s = get_session()
    s.add(CompanySettings(name="テスト会議所"))
    s.commit()
    s.close()
    opened = []
    monkeypatch.setattr(print_service, "open_pdf", opened.append)
    monkeypatch.setattr(pdf_helpers, "get_preview_dir", lambda: tmp_path)

    w = IssuanceCounterWidget("receipt", simplified=True)
    qtbot.addWidget(w)
    w._reload_master()
    w._reload_issuer_combo()
    row = w._rows[0]
    row.tmpl_combo.setEditText("参加費")
    row.price_edit.setText("3000")
    w._a4_chk.setChecked(a4)
    w._copy_chk.setChecked(copy)
    w._count_spin.setValue(count)
    w._honorific_combo.setCurrentText("御中")
    w._issue_date.setDate(QDate(2027, 1, 15))
    w._preview()

    s = get_session()
    assert s.query(Issuance).count() == 0      # プレビューは記録しない
    s.close()
    return PdfReader(opened[0]).pages


@pytest.mark.parametrize("a4,copy,count,pages,receipts,copies,landscape", [
    (False, True,  1, 1, 2, 1, False),
    (False, False, 1, 1, 1, 0, True),     # 控えなし1枚はA6横
    (False, False, 3, 2, 3, 0, False),
    (True,  True,  1, 1, 2, 1, True),
    (True,  True,  3, 2, 6, 3, True),
    (True,  False, 4, 1, 4, 0, True),
])
def test_preview_matches_print_settings(qtbot, memory_db, monkeypatch, tmp_path,
                                        a4, copy, count, pages, receipts,
                                        copies, landscape):
    result = _preview(qtbot, monkeypatch, tmp_path, a4=a4, copy=copy, count=count)
    text = "".join(p.extract_text() for p in result)
    assert len(result) == pages
    assert text.count("上記正に領収いたしました") == receipts
    assert text.count("（控え）") == copies
    assert (result[0].mediabox.width > result[0].mediabox.height) == landscape
    assert "御中" in text and "2027" in text
