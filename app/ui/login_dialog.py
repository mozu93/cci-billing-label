# app/ui/login_dialog.py
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QMessageBox, QCheckBox,
)
from app.database.connection import get_session
from app.services.staff_service import (
    MIN_PASSWORD_LENGTH,
    get_active_staff,
    get_staff,
    set_password,
    verify_password,
)
from app.utils import current_user, secret_store
from app.utils.app_config import get_config, save_config


def _with_reveal(edit: QLineEdit) -> tuple[QHBoxLayout, QPushButton]:
    """パスワード欄の右に、入力した文字を確かめる「表示」ボタンを付ける。"""
    button = QPushButton("表示")
    button.setCheckable(True)
    button.setAutoDefault(False)     # Enter で押されないようにする
    button.setFixedWidth(52)

    def _toggle(shown: bool):
        edit.setEchoMode(QLineEdit.EchoMode.Normal if shown
                         else QLineEdit.EchoMode.Password)
        button.setText("隠す" if shown else "表示")

    button.toggled.connect(_toggle)
    row = QHBoxLayout()
    row.setSpacing(4)
    row.addWidget(edit)
    row.addWidget(button)
    return row, button


class _SetPasswordDialog(QDialog):
    """初回ログイン時のパスワード設定ダイアログ。"""

    def __init__(self, staff_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("パスワードの初期設定")
        self.setFixedWidth(340)
        self._password = ""
        self._build(staff_name)

    def _build(self, staff_name):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        msg = QLabel(
            f"「{staff_name}」さん、初めてのログインです。\n"
            "パスワードを設定してください。"
        )
        msg.setWordWrap(True)
        layout.addWidget(msg)

        form = QFormLayout()
        form.setVerticalSpacing(3)
        form.setHorizontalSpacing(8)
        self._pw1 = QLineEdit()
        self._pw1.setEchoMode(QLineEdit.EchoMode.Password)
        self._pw2 = QLineEdit()
        self._pw2.setEchoMode(QLineEdit.EchoMode.Password)
        self._pw2.returnPressed.connect(self._ok)
        row1, self._reveal1 = _with_reveal(self._pw1)
        row2, self._reveal2 = _with_reveal(self._pw2)
        form.addRow("新しいパスワード：", row1)
        form.addRow("確認（再入力）：", row2)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QPushButton("設定してログイン")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self._ok)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _ok(self):
        pw1 = self._pw1.text()
        pw2 = self._pw2.text()
        if not pw1:
            QMessageBox.warning(self, "入力エラー", "パスワードを入力してください。")
            return
        if len(pw1) < MIN_PASSWORD_LENGTH:
            QMessageBox.warning(
                self, "入力エラー",
                f"パスワードは{MIN_PASSWORD_LENGTH}文字以上で設定してください。")
            return
        if pw1 != pw2:
            QMessageBox.warning(self, "入力エラー", "パスワードが一致しません。再入力してください。")
            self._pw1.clear()
            self._pw2.clear()
            self._pw1.setFocus()
            return
        self._password = pw1
        self.accept()

    def password(self) -> str:
        return self._password


class _PasswordInputDialog(QDialog):
    """通常ログイン時のパスワード入力ダイアログ。"""

    def __init__(self, staff_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ログイン")
        self.setFixedWidth(300)
        self._build(staff_name)

    def _build(self, staff_name):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        layout.addWidget(QLabel(f"「{staff_name}」のパスワードを入力してください。"))

        self._pw = QLineEdit()
        self._pw.setEchoMode(QLineEdit.EchoMode.Password)
        self._pw.setPlaceholderText("パスワード")
        self._pw.returnPressed.connect(self._ok)
        layout.addWidget(self._pw)

        btn_row = QHBoxLayout()
        btn_cancel = QPushButton("キャンセル")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("ログイン")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self._ok)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _ok(self):
        if not self._pw.text():
            QMessageBox.warning(self, "入力エラー", "パスワードを入力してください。")
            return
        self.accept()

    def password(self) -> str:
        return self._pw.text()


class ChangePasswordDialog(QDialog):
    """自分のパスワードを変更するダイアログ（ログイン済み状態で使用）。"""

    def __init__(self, staff_id: int, staff_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("パスワードの変更")
        self.setFixedWidth(340)
        self._staff_id = staff_id
        self._build(staff_name)

    def _build(self, staff_name):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        layout.addWidget(QLabel(f"「{staff_name}」のパスワードを変更します。"))

        form = QFormLayout()
        form.setVerticalSpacing(3)
        form.setHorizontalSpacing(8)
        self._cur = QLineEdit()
        self._cur.setEchoMode(QLineEdit.EchoMode.Password)
        self._new1 = QLineEdit()
        self._new1.setEchoMode(QLineEdit.EchoMode.Password)
        self._new2 = QLineEdit()
        self._new2.setEchoMode(QLineEdit.EchoMode.Password)
        self._new2.returnPressed.connect(self._ok)
        form.addRow("現在のパスワード：", self._cur)
        form.addRow("新しいパスワード：", self._new1)
        form.addRow("確認（再入力）：", self._new2)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("キャンセル")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("変更する")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self._ok)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    def _ok(self):
        session = get_session()
        try:
            staff = get_staff(session, self._staff_id)
            if staff and staff.password_hash:
                if not verify_password(session, self._staff_id, self._cur.text()):
                    QMessageBox.warning(self, "認証エラー", "現在のパスワードが違います。")
                    self._cur.clear()
                    self._cur.setFocus()
                    return
            new1 = self._new1.text()
            new2 = self._new2.text()
            if not new1:
                QMessageBox.warning(self, "入力エラー", "新しいパスワードを入力してください。")
                return
            if len(new1) < MIN_PASSWORD_LENGTH:
                QMessageBox.warning(
                    self, "入力エラー",
                    f"パスワードは{MIN_PASSWORD_LENGTH}文字以上で設定してください。")
                return
            if new1 != new2:
                QMessageBox.warning(self, "入力エラー", "パスワードが一致しません。")
                self._new1.clear()
                self._new2.clear()
                self._new1.setFocus()
                return
            set_password(session, self._staff_id, new1)
        finally:
            session.close()
        QMessageBox.information(self, "完了", "パスワードを変更しました。")
        self.accept()


class LoginDialog(QDialog):
    """担当者のID・パスワードを確認する。成功すると current_user を設定する。

    「パスワードを保存する」は入力欄を埋めるだけで、ログインは必ずボタンで行う。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ログイン")
        self.setFixedWidth(320)
        self._build()
        self._restore()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setVerticalSpacing(6)
        form.setHorizontalSpacing(8)

        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("担当者名")
        self._pw_edit = QLineEdit()
        self._pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._pw_edit.setPlaceholderText("パスワード（初回は空欄）")
        self._pw_edit.returnPressed.connect(self._login)

        form.addRow("ID：", self._name_edit)
        row, self._reveal = _with_reveal(self._pw_edit)
        form.addRow("パスワード：", row)
        layout.addLayout(form)
        self._pw_edit.textChanged.connect(self._allow_reveal_when_empty)

        self._reveal_hint = QLabel(
            "保存したパスワードは表示できません。\n"
            "入力欄を消して打ち直すと、表示できます。")
        self._reveal_hint.setStyleSheet("color: #555; font-size: 11px;")
        self._reveal_hint.hide()
        layout.addWidget(self._reveal_hint)

        self._remember = QCheckBox("パスワードを保存する")
        layout.addWidget(self._remember)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn = QPushButton("ログイン")
        btn.setDefault(True)
        btn.clicked.connect(self._login)
        btn_row.addWidget(btn)
        layout.addLayout(btn_row)

    def _restore(self):
        """前回の担当者名と、保存していればパスワードを入力欄に戻す。"""
        config = get_config()
        staff_id = config.get("last_login_staff_id")
        if not staff_id:
            return
        session = get_session()
        try:
            staff = get_staff(session, staff_id)
            if staff is None or not staff.is_active:
                return
            self._name_edit.setText(staff.name)
        finally:
            session.close()
        password = secret_store.unprotect(config.get("saved_password", ""))
        if password:
            self._pw_edit.setText(password)
            self._remember.setChecked(True)
            # 保存したパスワードは見せない（開いた人が読み取れてしまうため）
            self._reveal.setEnabled(False)
            self._reveal_hint.show()

    def _allow_reveal_when_empty(self, text: str):
        if not text:
            self._reveal.setEnabled(True)
            self._reveal_hint.hide()

    def _login(self):
        name = self._name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "入力エラー", "IDを入力してください。")
            return

        session = get_session()
        try:
            staff = next(
                (s for s in get_active_staff(session) if s.name == name), None
            )
            if staff is None:
                QMessageBox.warning(self, "認証エラー", "IDまたはパスワードが違います。")
                return

            if not staff.password_hash:
                # 初回：パスワード設定
                dlg = _SetPasswordDialog(staff.name, self)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    return
                password = dlg.password()
                set_password(session, staff.id, password)
            else:
                password = self._pw_edit.text()
                if not password:
                    QMessageBox.warning(self, "入力エラー", "パスワードを入力してください。")
                    return
                if not verify_password(session, staff.id, password):
                    QMessageBox.warning(self, "認証エラー", "IDまたはパスワードが違います。")
                    self._pw_edit.clear()
                    self._pw_edit.setFocus()
                    return

            staff_id = staff.id
            staff_name = staff.name
            staff_is_admin = bool(staff.is_admin)
        finally:
            session.close()

        config = get_config()
        config.pop("auto_login_staff_id", None)     # 旧版の自動ログイン設定
        config["last_login_staff_id"] = staff_id
        token = (secret_store.protect(password)
                 if self._remember.isChecked() else None)
        if token:
            config["saved_password"] = token
        else:
            config.pop("saved_password", None)
        save_config(config)

        current_user.set_current(staff_id, staff_name, staff_is_admin)
        self.accept()
