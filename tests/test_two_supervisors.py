# tests/test_two_supervisors.py
"""担当所属長は2人まで設定でき、発行通知は両方に届く。"""
from sqlalchemy import create_engine, inspect, text

from app.services.staff_service import (
    create_staff, get_staff, get_supervisor_emails, import_staff_from_csv,
    update_staff,
)


def _head(session, name, email):
    return create_staff(session, name, is_department_head=True, email=email).id


def test_notification_goes_to_both_supervisors(db_session):
    kacho = _head(db_session, "課長", "kacho@example.com")
    bucho = _head(db_session, "部長", "bucho@example.com")
    both = create_staff(db_session, "職員A", supervisor_id=kacho,
                        supervisor2_id=bucho).id
    same = create_staff(db_session, "職員B", supervisor_id=kacho,
                        supervisor2_id=kacho).id
    second_only = create_staff(db_session, "職員C", supervisor2_id=bucho).id

    assert get_supervisor_emails(db_session, both) == [
        "kacho@example.com", "bucho@example.com"]
    assert get_supervisor_emails(db_session, same) == ["kacho@example.com"]
    assert get_supervisor_emails(db_session, second_only) == ["bucho@example.com"]
    assert get_supervisor_emails(db_session, None) == []

    update_staff(db_session, both, "職員A", supervisor_id=kacho)
    assert get_staff(db_session, both).supervisor2_id is None


def test_csv_import_reads_second_supervisor(db_session, tmp_path):
    kacho = _head(db_session, "課長", "kacho@example.com")
    bucho = _head(db_session, "部長", "bucho@example.com")
    path = tmp_path / "staff.csv"
    path.write_text("氏名,担当所属長,担当所属長2\n新人,課長,部長\n",
                    encoding="utf-8-sig")
    import_staff_from_csv(db_session, str(path))
    ids = get_supervisor_emails(db_session, max(kacho, bucho) + 1)
    assert ids == ["kacho@example.com", "bucho@example.com"]


def test_existing_database_gets_the_new_column(tmp_path):
    from app.database.connection import _migrate
    from app.database.models import Base
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        # 2人目の列が無い旧版の職員表に作り直す
        conn.execute(text("DROP TABLE staff"))
        conn.execute(text(
            "CREATE TABLE staff (id INTEGER PRIMARY KEY, name VARCHAR(100), "
            "is_active BOOLEAN)"))
        conn.commit()
    _migrate(engine)
    assert "supervisor2_id" in [c["name"] for c in inspect(engine).get_columns("staff")]
    engine.dispose()


def test_staff_dialog_returns_both(qtbot):
    from types import SimpleNamespace as NS
    from app.ui.staff_management import _StaffDialog
    heads = [NS(id=1, name="課長", email="a@example.com"),
             NS(id=2, name="部長", email="b@example.com")]
    dialog = _StaffDialog(name="職員", supervisor_id=1, supervisor2_id=2,
                          department_heads=heads)
    qtbot.addWidget(dialog)
    assert dialog.values()[1:3] == (1, 2)
