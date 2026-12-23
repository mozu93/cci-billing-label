# tests/test_staff_service.py
import pytest
from app.services.staff_service import (
    create_staff, get_active_staff, deactivate_staff,
    set_password, verify_password,
)


def test_create_staff(db_session):
    staff = create_staff(db_session, "田中 太郎")
    assert staff.id is not None
    assert staff.name == "田中 太郎"
    assert staff.is_active is True


def test_get_active_staff(db_session):
    create_staff(db_session, "田中 太郎")
    create_staff(db_session, "鈴木 花子")
    result = get_active_staff(db_session)
    assert len(result) == 2


def test_deactivate_staff(db_session):
    staff = create_staff(db_session, "田中 太郎")
    deactivate_staff(db_session, staff.id)
    result = get_active_staff(db_session)
    assert len(result) == 0


def test_duplicate_name_raises(db_session):
    create_staff(db_session, "田中 太郎")
    with pytest.raises(Exception):
        create_staff(db_session, "田中 太郎")


def test_password_requires_at_least_eight_characters(db_session):
    staff = create_staff(db_session, "安全確認")

    with pytest.raises(ValueError, match="8文字以上"):
        set_password(db_session, staff.id, "short")


def test_password_hash_can_be_verified(db_session):
    staff = create_staff(db_session, "認証確認")
    set_password(db_session, staff.id, "secure-pass")

    assert verify_password(db_session, staff.id, "secure-pass") is True
    assert verify_password(db_session, staff.id, "wrong-pass") is False
