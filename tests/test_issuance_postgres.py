# tests/test_issuance_postgres.py
"""PostgreSQL（pg8000）でだけ起きる不具合の確認。

SQLiteは値の型が曖昧でも通るため、採番SQLはPostgreSQLで動かさないと検証できない。
環境変数 CCI_TEST_PG_URL に空のテスト用DBのURLを指定したときだけ実行する。
例: postgresql+pg8000://postgres@127.0.0.1:5432/cci_test
テスト後に全テーブルを削除するので、運用中のDBは指定しないこと。
"""
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base
from app.services.issuance_service import (
    create_direct_issuances, get_next_doc_number,
)

PG_URL = os.environ.get("CCI_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG_URL, reason="CCI_TEST_PG_URL が未指定")

LINES = [dict(item_template_id=None, item_name="受験料", quantity=1, unit="人",
              unit_price=3000, tax_rate=0, line_total=3000)]


@pytest.fixture
def pg_session():
    engine = create_engine(PG_URL)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_doc_numbers_are_reserved_on_postgres(pg_session):
    assert get_next_doc_number(pg_session, "receipt", 2026, 12) == "RCP-202612-0001"
    pg_session.commit()
    batch = create_direct_issuances(
        pg_session, LINES, recipient_organization="", recipient_name="",
        doc_type="receipt", fiscal_year=2026, month=12, count=100)
    assert [batch[0].doc_number, batch[-1].doc_number] == [
        "RCP-202612-0002", "RCP-202612-0101"]
    assert get_next_doc_number(pg_session, "invoice", 2027, 4) == "INV-2027-0001"
