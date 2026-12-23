# tests/test_login_dialog.py
"""起動時はID・パスワードで本人確認する。保存したパスワードは入力欄に戻すだけ。"""
import pytest
from PyQt6.QtWidgets import QMessageBox

from app.utils import current_user, secret_store


@pytest.fixture
def config(monkeypatch):
    from app.ui import login_dialog
    data: dict = {}
    monkeypatch.setattr(login_dialog, "get_config", lambda: data)
    monkeypatch.setattr(login_dialog, "save_config", lambda value: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    yield data
    current_user.set_current(None, "")


def _staff(password="correct-pass"):
    from app.database.connection import get_session
    from app.services.staff_service import create_staff, set_password
    session = get_session()
    staff_id = create_staff(session, "職員").id
    set_password(session, staff_id, password)
    session.close()
    return staff_id


def _dialog(qtbot):
    from app.ui.login_dialog import LoginDialog
    dialog = LoginDialog()
    qtbot.addWidget(dialog)
    return dialog


def _login(dialog, password, remember):
    dialog._name_edit.setText("職員")
    dialog._pw_edit.setText(password)
    dialog._remember.setChecked(remember)
    dialog._login()


def test_wrong_password_is_rejected(qtbot, memory_db, config):
    _staff()
    _login(_dialog(qtbot), "wrong-pass", True)
    assert current_user.get_id() is None
    assert "saved_password" not in config


def test_saved_password_is_encrypted_and_restored(qtbot, memory_db, config):
    staff_id = _staff()
    _login(_dialog(qtbot), "correct-pass", True)
    assert current_user.get_id() == staff_id
    assert "correct-pass" not in str(config)

    current_user.set_current(None, "")
    again = _dialog(qtbot)
    assert (again._name_edit.text(), again._pw_edit.text()) == ("職員", "correct-pass")
    assert current_user.get_id() is None      # ボタンを押すまではログインしない


def test_unchecked_login_forgets_password(qtbot, memory_db, config):
    _staff()
    _login(_dialog(qtbot), "correct-pass", True)
    _login(_dialog(qtbot), "correct-pass", False)
    again = _dialog(qtbot)
    assert again._pw_edit.text() == ""
    assert again._name_edit.text() == "職員"


def test_broken_saved_value_is_ignored():
    assert secret_store.unprotect("こわれた値") is None
    assert secret_store.unprotect("") is None


def test_reveal_button_shows_typed_password(qtbot, memory_db, config):
    from PyQt6.QtWidgets import QLineEdit
    _staff()
    dialog = _dialog(qtbot)
    dialog._pw_edit.setText("Abc")
    dialog._reveal.click()
    assert dialog._pw_edit.echoMode() == QLineEdit.EchoMode.Normal
    dialog._reveal.click()
    assert dialog._pw_edit.echoMode() == QLineEdit.EchoMode.Password


def test_saved_password_cannot_be_revealed(qtbot, memory_db, config):
    _staff()
    _login(_dialog(qtbot), "correct-pass", True)
    again = _dialog(qtbot)
    assert not again._reveal.isEnabled()
    again._pw_edit.setText("correct-passX")      # 書き足しても読めない
    assert not again._reveal.isEnabled()
    again._pw_edit.clear()
    assert again._reveal.isEnabled()
