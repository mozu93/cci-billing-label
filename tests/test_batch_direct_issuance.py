# tests/test_batch_direct_issuance.py
"""簡易インボイスのまとめ発行：DBとの往復を件数に比例させない。"""
from sqlalchemy import event

from app.database.models import Issuance, Payment
from app.services.issuance_service import (
    create_direct_issuance, create_direct_issuances, get_next_doc_numbers,
)

LINES = [dict(item_template_id=None, item_name="受験料", quantity=1, unit="人",
              unit_price=3000, tax_rate=0, line_total=3000)]


def _issue(session, count, **kw):
    return create_direct_issuances(
        session, LINES, recipient_organization="", recipient_name="",
        doc_type="receipt", fiscal_year=2026, month=12, count=count, **kw)


def test_numbers_are_sequential_and_continue_from_single_issue(db_session):
    first = create_direct_issuance(
        db_session, LINES, recipient_organization="", recipient_name="",
        doc_type="receipt", fiscal_year=2026, month=12)
    batch = _issue(db_session, 3)
    nums = [first.doc_number] + [i.doc_number for i in batch]
    assert nums == [f"RCP-202612-{n:04d}" for n in (1, 2, 3, 4)]
    # 続けて単発で発行しても番号が続く
    after = create_direct_issuance(
        db_session, LINES, recipient_organization="", recipient_name="",
        doc_type="receipt", fiscal_year=2026, month=12)
    assert after.doc_number == "RCP-202612-0005"


def test_each_receipt_has_lines_and_payment(db_session):
    batch = _issue(db_session, 5)
    assert [len(i.lines) for i in batch] == [1] * 5
    assert all(i.status == "支払済み" and int(i.amount) == 3000 for i in batch)
    assert db_session.query(Payment).count() == 5


def test_hundred_receipts_use_few_queries(db_session):
    count = {"n": 0}

    @event.listens_for(db_session.get_bind(), "before_cursor_execute")
    def _count(conn, cur, statement, *a, **k):
        # INSERT の回数はDBドライバで変わる（PostgreSQLはまとめて送れる）。
        # 件数に比例しがちな読み直し（SELECT）だけを数える。
        if statement.lstrip().upper().startswith("SELECT"):
            count["n"] += 1

    batch = _issue(db_session, 100)
    assert len(batch) == 100
    # 1件ずつ処理していた頃は件数に比例して数百回。一定数に収まることを確かめる
    assert count["n"] < 10
    before = count["n"]
    for i in batch:          # PDF作成が触る属性で、追加の問い合わせが出ない
        _ = (i.doc_number, i.amount, [l.item_name for l in i.lines])
    assert count["n"] == before


def test_failure_rolls_back_numbers_and_rows(db_session, monkeypatch):
    import app.services.issuance_service as svc

    def boom(*a, **k):
        raise RuntimeError("DB error")
    monkeypatch.setattr(db_session, "commit", boom)
    try:
        _issue(db_session, 3)
    except RuntimeError:
        pass
    db_session.rollback()
    assert db_session.query(Issuance).count() == 0
    assert get_next_doc_numbers(db_session, "receipt", 2026, 12, 1) == ["RCP-202612-0001"]


def test_pdf_generators_report_progress(db_session, tmp_path):
    from app.database.models import CompanySettings
    from app.services.pdf.receipt_pdf import (
        generate_receipt_originals_pdf, generate_receipts_a4_pdf,
    )
    company = CompanySettings(name="発行元", is_default=True)
    db_session.add(company)
    db_session.commit()
    batch = _issue(db_session, 5)

    seen = []
    generate_receipts_a4_pdf(batch, company, str(tmp_path / "a4.pdf"),
                             include_copy=True, on_progress=seen.append)
    assert seen[-1] == 5 and seen == sorted(seen)

    seen = []
    generate_receipt_originals_pdf(batch, company, str(tmp_path / "a5.pdf"),
                                   on_progress=seen.append)
    assert seen[-1] == 5 and seen == sorted(seen)
