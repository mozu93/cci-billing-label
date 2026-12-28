# app/ui/approval_flow.py
"""発行の直前に承認を取る。"""
import threading

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton,
    QVBoxLayout,
)

from app.database.connection import get_session
from app.services import approval_service
from app.ui import m365_mail_worker
from app.utils import app_config, current_user


class Ticket:
    """使うことにした承認1件。発行が終わったら finish() を呼ぶ。"""

    def __init__(self, approval_id: int, approver_name: str = ""):
        self.approval_id = approval_id
        self.approver_name = approver_name

    def finish(self, doc_numbers: list[str]) -> None:
        """発行した番号を残す。空なら、承認は使わなかったことにする。"""
        session = get_session()
        try:
            approval_service.finish(session, self.approval_id, doc_numbers)
        finally:
            session.close()


class ApprovalRequestDialog(QDialog):
    """内容を示して、「この場で承認」か「承認を依頼」を選んでもらう。"""

    def __init__(self, parent, kind: str, content: dict, summary: str):
        super().__init__(parent)
        self.setWindowTitle("発行の承認")
        self.resize(520, 440)
        self._kind, self._content, self._summary = kind, content, summary
        self.approval_id: int | None = None      # この場で承認されたら入る
        self.request_id: int | None = None       # 依頼を出したら入る

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("次の内容は、担当所属長の承認が必要です。"))
        detail = QPlainTextEdit(summary)
        detail.setReadOnly(True)
        layout.addWidget(detail, 1)

        form = QFormLayout()
        self._approver = QComboBox()
        session = get_session()
        try:
            for staff in approval_service.approvers_for(session, current_user.get_id()):
                self._approver.addItem(staff.name, staff.id)
        finally:
            session.close()
        self._password = QLineEdit()
        self._password.setEchoMode(QLineEdit.EchoMode.Password)
        self._password.setPlaceholderText("承認する所属長本人が入力してください")
        form.addRow("承認者：", self._approver)
        form.addRow("承認者のパスワード：", self._password)
        layout.addLayout(form)

        row = QHBoxLayout()
        self._btn_request = QPushButton("承認を依頼（所属長のPCで承認）")
        self._btn_request.clicked.connect(self._request)
        self._btn_here = QPushButton("この場で承認して発行")
        self._btn_here.clicked.connect(self._approve_here)
        btn_cancel = QPushButton("キャンセル")
        btn_cancel.clicked.connect(self.reject)
        for button in (self._btn_request, self._btn_here, btn_cancel):
            button.setAutoDefault(False)
        self._btn_here.setDefault(True)
        row.addWidget(self._btn_request)
        row.addStretch()
        row.addWidget(self._btn_here)
        row.addWidget(btn_cancel)
        layout.addLayout(row)

    def _approve_here(self):
        session = get_session()
        try:
            approval = approval_service.approve_in_person(
                session, current_user.get_id(), self._kind, self._content,
                self._summary, self._approver.currentData(), self._password.text())
            self.approval_id = approval.id
        except ValueError as e:
            self._password.clear()
            QMessageBox.warning(self, "承認できません", str(e))
            return
        finally:
            session.close()
        self._password.clear()
        self.accept()

    def _request(self):
        session = get_session()
        try:
            self.request_id = approval_service.request_approval(
                session, current_user.get_id(), self._kind, self._content,
                self._summary).id
        except ValueError as e:
            QMessageBox.warning(self, "依頼できません", str(e))
            return
        finally:
            session.close()
        self.accept()


def send_request_mail(parent, request_id: int) -> str:
    """承認できる所属長へ依頼をメールする。画面に出す結果の文を返す。"""
    client_id = app_config.get_m365_client_id()
    tenant_id = app_config.get_m365_tenant_id()
    if not client_id or not tenant_id:
        return ("このPCはメール送信が未設定のため、メールは送っていません。\n"
                "所属長に直接声をかけてください。")
    session = get_session()
    try:
        recipients, subject, body = approval_service.request_mail(session, request_id)
    finally:
        session.close()
    if not recipients:
        return ("所属長のメールアドレスが未登録のため、メールは送っていません。\n"
                "所属長に直接声をかけてください。")

    worker = m365_mail_worker.M365MailWorker(
        client_id, tenant_id, recipients, subject, body)
    errors: list[str] = []
    worker.failed.connect(errors.append, Qt.ConnectionType.DirectConnection)
    # QThread は使わない（待たずに閉じても破棄で落ちず、終了時は送信完了を待つ）
    thread = threading.Thread(target=worker.run, name="approval-request-mail",
                              daemon=False)
    thread.start()
    progress = QProgressDialog(
        "承認依頼のメールを送信中…", "待たずに閉じる", 0, 0, parent)
    progress.setWindowTitle("承認依頼")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(500)
    while thread.is_alive() and not progress.wasCanceled():
        QApplication.processEvents()
        thread.join(0.05)
    progress.close()
    if errors:
        return (f"メールを送信できませんでした：{errors[0]}\n"
                "依頼は登録されています。所属長に直接声をかけてください。")
    if thread.is_alive():
        return "メールは送信中です。届かない場合は所属長に声をかけてください。"
    return "所属長にメールを送りました。\n" + "、".join(recipients)


def obtain_approval(parent, kind: str, content: dict, summary: str) -> Ticket | None:
    """この内容を発行してよい承認を確保する。今は発行できないときは None。"""
    session = get_session()
    try:
        found = approval_service.find_approved(
            session, current_user.get_id(), content)
        approval_id = found.id if found else None
    finally:
        session.close()

    if approval_id is None:
        dialog = ApprovalRequestDialog(parent, kind, content, summary)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        if dialog.request_id is not None:
            mail_result = send_request_mail(parent, dialog.request_id)
            QMessageBox.information(
                parent, "承認を依頼しました",
                f"{mail_result}\n\n"
                "所属長が承認した後、同じ内容でもう一度「発行する」を押してください。\n"
                "（この時点では、番号も入金の記録もできていません）")
            return None
        approval_id = dialog.approval_id

    session = get_session()
    try:
        claimed = approval_service.claim(session, approval_id)
        approver_name = approval_service.approver_name_of(session, approval_id)
    finally:
        session.close()
    if not claimed:
        QMessageBox.warning(parent, "発行できません", "この承認はすでに使われています。")
        return None
    return Ticket(approval_id, approver_name)
