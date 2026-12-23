# tests/test_staff_export_import.py
"""職員をエクスポートし、編集して、そのまま取り込み直せる。"""
import openpyxl
import pytest

from app.database.models import Staff
from app.services.staff_service import (
    create_staff, export_staff_to_excel, import_staff_from_csv, set_admin,
    set_password, verify_password,
)


@pytest.fixture
def people(db_session):
    boss = create_staff(db_session, "課長", is_department_head=True,
                        email="k@example.com").id
    clerk = create_staff(db_session, "職員", supervisor_id=boss).id
    set_password(db_session, clerk, "password-1")
    set_admin(db_session, clerk, True)
    return boss, clerk


def _export(session, tmp_path):
    path = str(tmp_path / "staff.xlsx")
    export_staff_to_excel(session, path)
    return path


def _edit(path, name, **values):
    book = openpyxl.load_workbook(path)
    sheet = book.active
    headers = [c.value for c in sheet[1]]
    row = next(r for r in sheet.iter_rows(min_row=2)
               if r[headers.index("氏名")].value == name)
    for header, value in values.items():
        row[headers.index(header)].value = value
    book.save(path)


def test_unchanged_file_changes_nothing(db_session, people, tmp_path):
    assert import_staff_from_csv(db_session, _export(db_session, tmp_path)) == (0, 0)


def test_edited_file_updates_the_same_people(db_session, people, tmp_path):
    boss, clerk = people
    path = _export(db_session, tmp_path)
    _edit(path, "職員", 氏名="職員（改姓）", メール="c@example.com", 担当所属長2="部長")
    book = openpyxl.load_workbook(path)
    book.active.append([None, "部長", "b@example.com", "○", "", ""])  # 後の行を参照できる
    book.save(path)

    assert import_staff_from_csv(db_session, path) == (1, 1)

    staff = db_session.get(Staff, clerk)
    bucho = db_session.query(Staff).filter_by(name="部長").one()
    assert (staff.name, staff.email) == ("職員（改姓）", "c@example.com")
    assert (staff.supervisor_id, staff.supervisor2_id) == (boss, bucho.id)
    # ファイルに無い情報は変わらない
    assert staff.is_admin and verify_password(db_session, clerk, "password-1")


def test_missing_columns_are_left_alone(db_session, people, tmp_path):
    boss, clerk = people
    path = tmp_path / "old.csv"
    path.write_text("氏名,メール\n職員,new@example.com\n", encoding="cp932")
    assert import_staff_from_csv(db_session, str(path)) == (0, 1)
    assert db_session.get(Staff, clerk).supervisor_id == boss


@pytest.mark.parametrize("edits,message", [
    ({"担当所属長": "存在しない"}, "存在しない"),
    ({"氏名": "課長"}, "重複"),
    ({"ID": 9999}, "ID"),
    ({"氏名": ""}, "氏名"),
])
def test_wrong_file_changes_nothing(db_session, people, tmp_path, edits, message):
    path = _export(db_session, tmp_path)
    _edit(path, "課長", メール="changed@example.com")
    _edit(path, "職員", **edits)
    with pytest.raises(ValueError, match=message):
        import_staff_from_csv(db_session, path)
    assert db_session.query(Staff).count() == 2
    assert db_session.get(Staff, people[0]).email == "k@example.com"
