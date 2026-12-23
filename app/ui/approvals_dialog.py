# app/ui/approvals_dialog.py
"""承認の状況。所属長は依頼を承認・差し戻し、担当者は自分の依頼を確かめる。"""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from app.database.connection import get_session
from app.services import approval_service
from app.utils import current_user


def _table(headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.horizontalHeader().setSectionResizeMode(
        len(headers) - 1, QHeaderView.ResizeMode.Stretch)
    return table


class ApprovalsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("発行の承認")
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        page = QWidget()
        box = QVBoxLayout(page)
        self._pending = _table(["依頼日時", "依頼者", "内容"])
        self._pending.itemSelectionChanged.connect(self._show_detail)
        box.addWidget(self._pending, 1)
        self._detail = QPlainTextEdit()
        self._detail.setReadOnly(True)
        box.addWidget(self._detail, 1)
        row = QHBoxLayout()
        row.addStretch()
        self._btn_approve = QPushButton("承認")
        self._btn_approve.clicked.connect(lambda: self._decide(True))
        self._btn_reject = QPushButton("差し戻し…")
        self._btn_reject.clicked.connect(lambda: self._decide(False))
        row.addWidget(self._btn_approve)
        row.addWidget(self._btn_reject)
        box.addLayout(row)
        tabs.addTab(page, "承認待ち（自分が承認）")

        page = QWidget()
        box = QVBoxLayout(page)
        self._mine = _table(["依頼日時", "状態", "承認者", "理由", "内容"])
        box.addWidget(self._mine)
        box.addWidget(QLabel(
            "承認済みの依頼は、同じ内容で「発行する」を押すと発行できます。"
            "単発発行は「依頼を呼び出す」で入力を戻せます。"))
        tabs.addTab(page, "自分の依頼")
        self._load()

    def _load(self):
        session = get_session()
        try:
            pending = [
                (r.id, r.summary,
                 [r.created_at.strftime("%m/%d %H:%M"), r.requester_name,
                  r.summary.split("\n")[0]])
                for r in approval_service.pending_for(session, current_user.get_id())]
            mine = [
                [r.created_at.strftime("%m/%d %H:%M"), r.status, r.approver_name or "",
                 r.comment or "", r.summary.split("\n")[0]]
                for r in approval_service.requests_of(session, current_user.get_id())]
        finally:
            session.close()

        self._pending.setRowCount(len(pending))
        for row, (approval_id, summary, values) in enumerate(pending):
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, approval_id)
                item.setData(Qt.ItemDataRole.UserRole + 1, summary)
                self._pending.setItem(row, col, item)
        self._mine.setRowCount(len(mine))
        for row, values in enumerate(mine):
            for col, value in enumerate(values):
                self._mine.setItem(row, col, QTableWidgetItem(value))
        if pending:
            self._pending.selectRow(0)
        self._show_detail()

    def _selected(self) -> QTableWidgetItem | None:
        rows = self._pending.selectionModel().selectedRows()
        return self._pending.item(rows[0].row(), 0) if rows else None

    def _show_detail(self):
        item = self._selected()
        self._detail.setPlainText(item.data(Qt.ItemDataRole.UserRole + 1) if item else "")
        self._btn_approve.setEnabled(item is not None)
        self._btn_reject.setEnabled(item is not None)

    def _decide(self, approve: bool):
        item = self._selected()
        if item is None:
            return
        comment = ""
        if not approve:
            comment, ok = QInputDialog.getText(self, "差し戻し", "差し戻しの理由：")
            if not ok:
                return
        session = get_session()
        try:
            approval_service.decide(
                session, item.data(Qt.ItemDataRole.UserRole),
                current_user.get_id(), approve, comment)
        except ValueError as e:
            QMessageBox.warning(self, "処理できません", str(e))
        finally:
            session.close()
        self._load()
