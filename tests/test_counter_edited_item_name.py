# tests/test_counter_edited_item_name.py
"""テンプレートを選んだ後に項目の文字を直すと、直した内容が使われる。"""
import pytest


def _setup(qtbot, doc_type="receipt", **kwargs):
    from app.database.connection import get_session
    from app.services.category_service import create_category
    from app.services.item_template_service import create_item_template
    from app.ui.issuance_counter import IssuanceCounterWidget

    s = get_session()
    cat = create_category(s, "セミナー")
    tmpl_id = create_item_template(s, cat.id, "セミナー参加費",
                                   3000, "名", 10, "both", "").id
    s.close()

    w = IssuanceCounterWidget(doc_type, **kwargs)
    qtbot.addWidget(w)
    w._reload_master()
    row = w._rows[0]
    row.tmpl_combo.setCurrentIndex(row.tmpl_combo.findData(tmpl_id))
    return w, row, tmpl_id


def test_unedited_template_uses_template_name(qtbot, memory_db):
    # 業務名未選択の一覧は「項目名（業務名）」表示だが、品目名は項目名だけ
    w, _, tmpl_id = _setup(qtbot, simplified=True)
    line = w._collect_lines_data()[0]
    assert (line["item_template_id"], line["item_name"]) == (tmpl_id, "セミナー参加費")


def test_edited_text_is_used_and_keeps_template(qtbot, memory_db):
    w, row, tmpl_id = _setup(qtbot, simplified=True)
    row.tmpl_combo.setEditText("1月セミナー参加費")
    line = w._collect_lines_data()[0]
    assert (line["item_template_id"], line["item_name"]) == (tmpl_id, "1月セミナー参加費")
    assert row.btn_save_tmpl.isEnabled()

    w._reload_master()   # タブを切り替えて戻っても消えない
    assert w._collect_lines_data()[0]["item_name"] == "1月セミナー参加費"


def test_cleared_text_drops_the_line(qtbot, memory_db):
    w, row, _ = _setup(qtbot, simplified=True)
    row.tmpl_combo.setEditText("")
    assert w._collect_lines_data() == []


@pytest.mark.parametrize("saved", ["1月セミナー参加費", "セミナー参加費"])
def test_edit_mode_restores_saved_name(qtbot, memory_db, saved):
    from app.database.connection import get_session
    from app.services.issuance_service import create_direct_issuance

    w, row, tmpl_id = _setup(qtbot, "invoice")
    s = get_session()
    iss_id = create_direct_issuance(
        s, lines_data=[{"item_template_id": tmpl_id, "item_name": saved,
                        "quantity": 1, "unit": "名", "unit_price": 3000,
                        "tax_rate": 10}],
        recipient_organization="○○商事", recipient_name="",
        doc_type="invoice", fiscal_year=2026, month=12).id
    s.close()

    from app.ui.issuance_counter import IssuanceCounterWidget
    edit = IssuanceCounterWidget("invoice", edit_issuance_id=iss_id)
    qtbot.addWidget(edit)
    edit._reload_master()
    edit._load_edit_data()
    assert edit._collect_lines_data()[0]["item_name"] == saved
