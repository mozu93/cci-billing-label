# app/ui/reissue_tab.py
import os
from datetime import date
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QCheckBox, QComboBox, QLabel, QHeaderView, QMessageBox, QLineEdit,
    QInputDialog,
)
from PyQt6.QtCore import Qt, QTimer
from app.database.connection import get_session
from app.services.project_service import (
    get_projects, get_project_by_id, get_member_emails
)
from app.services.issuance_service import (
    get_issuance, get_issuance_with_lines, search_reissuable_issuances,
    void_receipts, VOID_STATUS,
)
from app.services.category_service import get_active_categories, get_category_names
from app.ui.staff_auth import may_void, VOID_DENIED
from app.utils import current_user

COL_CHK  = 0
COL_NUM  = 1
COL_DATE = 2
COL_CAT  = 3
COL_PROJ = 4
COL_DEST = 5
COL_AMT  = 6
COL_TYPE = 7
COL_STAT = 8
COL_MAIL = 9
COL_DELIVERY = 10

_TYPE_LABEL = {"invoice": "請求書", "receipt": "領収書"}
# 単発発行は件名に相当するものがないため、件名列にはこの目印を表示する
_DIRECT_ISSUANCE_LABEL = "※単発発行"


class ReissueWidget(QWidget):
    def __init__(self):
        super().__init__()
        self._all_projects: list = []
        self._build()
        self._load_filter_data()
        self._refresh_permissions()

    def showEvent(self, event):
        super().showEvent(event)
        self._load_filter_data()
        self._refresh_permissions()

    def _refresh_permissions(self):
        """権限の無い操作はボタンを押せなくする。"""
        void = may_void()
        self._btn_void.setEnabled(void)
        self._btn_void.setToolTip(
            "単発発行の領収書を取り消し、入金の記録を削除します（事前発行の余り・書き損じ用）"
            if void else VOID_DENIED)

    def _build(self):
        layout = QVBoxLayout(self)

        # ── フィルタ行 ────────────────────────────────────────────────
        top = QHBoxLayout()

        top.addWidget(QLabel("年度："))
        self._year_combo = QComboBox()
        self._year_combo.setMinimumWidth(95)
        # 年度は4月始まり（他の画面とそろえる）。「すべて」・翌年度・今年度…の順
        from app.services.issuance_service import fiscal_year_of
        y = fiscal_year_of(date.today())
        self._year_combo.addItem("すべて", None)
        for yr in range(y + 1, y - 5, -1):
            self._year_combo.addItem(f"{yr}年度", yr)
        self._year_combo.setCurrentIndex(2)
        self._year_combo.currentIndexChanged.connect(self._on_year_cat_changed)
        top.addWidget(self._year_combo)

        top.addWidget(QLabel("業務区分："))
        self._cat_combo = QComboBox()
        self._cat_combo.setMinimumWidth(120)
        self._cat_combo.currentIndexChanged.connect(self._on_year_cat_changed)
        top.addWidget(self._cat_combo)

        top.addWidget(QLabel("件名："))
        self._proj_combo = QComboBox()
        self._proj_combo.setMinimumWidth(220)
        self._proj_combo.currentIndexChanged.connect(self._load)
        top.addWidget(self._proj_combo)

        top.addWidget(QLabel("種別："))
        self._type_combo = QComboBox()
        self._type_combo.addItem("すべて",  None)
        self._type_combo.addItem("請求書", "invoice")
        self._type_combo.addItem("領収書", "receipt")
        self._type_combo.currentIndexChanged.connect(self._load)
        top.addWidget(self._type_combo)

        layout.addLayout(top)

        # ── 検索行・発行方法・アクションボタン ────────────────────────
        search_row = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("宛先・件名で絞り込み")
        self._search_timer = QTimer()
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._apply_search)
        self._search.textChanged.connect(lambda: self._search_timer.start(300))
        search_row.addWidget(QLabel("検索："))
        search_row.addWidget(self._search)

        search_row.addWidget(QLabel("発行方法："))
        self._delivery_combo = QComboBox()
        self._delivery_combo.addItems(["印刷", "メール送付"])
        self._delivery_combo.setFixedWidth(110)
        search_row.addWidget(self._delivery_combo)

        search_row.addStretch()

        _blue_ss = (
            "QPushButton { background: #2563EB; color: white; border-radius: 4px;"
            " font-weight: bold; padding: 0 16px; }"
            "QPushButton:hover { background: #1D4ED8; }"
            "QPushButton:disabled { background: #94A3B8; color: white; }"
        )
        self._btn_edit = QPushButton("内容修正")
        self._btn_edit.setFixedHeight(36)
        self._btn_edit.setEnabled(False)
        self._btn_edit.setStyleSheet(_blue_ss)
        self._btn_edit.clicked.connect(self._edit_issuance)
        search_row.addWidget(self._btn_edit)

        self._btn_reissue = QPushButton("再発行（PDF再出力）")
        self._btn_reissue.setFixedHeight(36)
        self._btn_reissue.setStyleSheet(_blue_ss)
        self._btn_reissue.clicked.connect(self._reissue)
        search_row.addWidget(self._btn_reissue)
        self._btn_void = QPushButton("取消")
        self._btn_void.setFixedHeight(36)
        self._btn_void.clicked.connect(self._void)
        search_row.addWidget(self._btn_void)
        self._btn_trace = QPushButton("配信状況を更新")
        self._btn_trace.setFixedHeight(36)
        self._btn_trace.clicked.connect(self._refresh_delivery_status)
        search_row.addWidget(self._btn_trace)
        layout.addLayout(search_row)

        # ── 領収書の印刷方法 ─────────────────────────────────────────
        from app.utils.app_config import get_config
        opts = get_config().get("last_reissue_receipt", {})
        receipt_row = QHBoxLayout()
        receipt_row.addWidget(QLabel("領収書の印刷："))
        self._copy_chk = QCheckBox("控えを出力する")
        self._copy_chk.setChecked(opts.get("include_copy", True))
        receipt_row.addWidget(self._copy_chk)
        self._a4_chk = QCheckBox("A4用紙に4枚並べて印刷する")
        self._a4_chk.setChecked(opts.get("a4_four_up", False))
        self._a4_chk.setToolTip(
            "A4横・2列×2段。選んだ領収書を、1つのPDFに詰めて並べます。")
        receipt_row.addWidget(self._a4_chk)
        receipt_row.addStretch()
        layout.addLayout(receipt_row)
        # メール添付は常にA6横・原本のみ
        self._delivery_combo.currentTextChanged.connect(
            lambda method: [chk.setEnabled(method == "印刷")
                            for chk in (self._copy_chk, self._a4_chk)])

        # ── テーブル ─────────────────────────────────────────────────
        self._table = QTableWidget(0, 11)
        self._table.setHorizontalHeaderLabels(
            ["", "発行番号", "発行日", "業務名", "件名", "宛先", "金額", "種別", "状態", "メール", "配信"])
        hdr = self._table.horizontalHeader()
        hdr.setSortIndicatorShown(True)
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(COL_CHK, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(COL_CHK,  30)
        self._table.setColumnWidth(COL_NUM,  100)
        self._table.setColumnWidth(COL_DATE, 90)
        self._table.setColumnWidth(COL_CAT,  140)
        self._table.setColumnWidth(COL_PROJ, 160)
        self._table.setColumnWidth(COL_DEST, 140)
        self._table.setColumnWidth(COL_AMT,  90)
        self._table.setColumnWidth(COL_TYPE, 60)
        self._table.setColumnWidth(COL_STAT, 70)
        self._table.setColumnWidth(COL_MAIL, 180)
        self._table.setColumnWidth(COL_DELIVERY, 110)
        hdr.setStretchLastSection(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._table.setSortingEnabled(True)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self._table)

        self._count_lbl = QLabel("")
        self._count_lbl.setStyleSheet("color:#555; font-size:11px;")
        layout.addWidget(self._count_lbl)

    # ── フィルタデータ初期化 ──────────────────────────────────────────

    def _load_filter_data(self):
        session = get_session()
        try:
            self._all_projects = get_projects(session)
            cats = get_active_categories(session)
        finally:
            session.close()

        used_cat_ids = {p.category_id for p in self._all_projects}
        current_cat = self._cat_combo.currentData()
        self._cat_combo.blockSignals(True)
        self._cat_combo.clear()
        self._cat_combo.addItem("すべて", None)
        for c in cats:
            if c.id in used_cat_ids:
                self._cat_combo.addItem(c.name, c.id)
        for i in range(self._cat_combo.count()):
            if self._cat_combo.itemData(i) == current_cat:
                self._cat_combo.setCurrentIndex(i)
                break
        self._cat_combo.blockSignals(False)

        self._refresh_proj_combo()

    def _on_year_cat_changed(self):
        self._refresh_proj_combo()

    def _refresh_proj_combo(self):
        sel_year = self._year_combo.currentData()
        sel_cat  = self._cat_combo.currentData()
        current_id = self._proj_combo.currentData()

        self._proj_combo.blockSignals(True)
        self._proj_combo.clear()
        self._proj_combo.addItem("すべて", None)
        for p in self._all_projects:
            if sel_year is not None and p.fiscal_year != sel_year:
                continue
            if sel_cat is not None and p.category_id != sel_cat:
                continue
            self._proj_combo.addItem(p.name, p.id)
        for i in range(self._proj_combo.count()):
            if self._proj_combo.itemData(i) == current_id:
                self._proj_combo.setCurrentIndex(i)
                break
        self._proj_combo.blockSignals(False)
        self._load()

    # ── データ読み込み ────────────────────────────────────────────────

    def _load(self):
        year     = self._year_combo.currentData()
        proj_id  = self._proj_combo.currentData()
        doc_type = self._type_combo.currentData()

        session = get_session()
        try:
            rows = search_reissuable_issuances(
                session, fiscal_year=year, project_id=proj_id,
                doc_type=doc_type)

            # PM→メール有無をまとめて取得
            pm_ids = {iss.project_member_id for iss, _ in rows if iss.project_member_id}
            pm_email_map = get_member_emails(session, pm_ids)
            cat_names = get_category_names(session)
        finally:
            session.close()

        self._table.setSortingEnabled(False)
        self._table.setRowCount(0)
        for iss, proj in rows:
            r = self._table.rowCount()
            self._table.insertRow(r)

            dest   = (iss.recipient_organization or iss.recipient_name or "").strip()
            issued = iss.issued_at.strftime("%Y/%m/%d") if iss.issued_at else ""
            mail_addr = (
                (getattr(iss, "recipient_email", "") or "").strip()
                or (pm_email_map.get(iss.project_member_id, "")
                    if iss.project_member_id else "")
            )
            # 単発発行は Project.name に業務名が入っており、件名は無い
            if proj.project_type == "counter":
                cat_label = proj.name or ""
                proj_label = _DIRECT_ISSUANCE_LABEL
            else:
                cat_label = cat_names.get(proj.category_id, "")
                proj_label = proj.name or ""

            # チェックボックス列
            chk_item = QTableWidgetItem("")
            chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk_item.setCheckState(Qt.CheckState.Unchecked)
            chk_item.setData(Qt.ItemDataRole.UserRole,     iss.id)
            chk_item.setData(Qt.ItemDataRole.UserRole + 1, proj.project_type)
            chk_item.setData(Qt.ItemDataRole.UserRole + 2, iss.status)
            chk_item.setData(Qt.ItemDataRole.UserRole + 3, iss.doc_type)
            self._table.setItem(r, COL_CHK, chk_item)

            for col, val in [
                (COL_NUM,  iss.doc_number or ""),
                (COL_DATE, issued),
                (COL_CAT,  cat_label),
                (COL_PROJ, proj_label),
                (COL_DEST, dest),
                (COL_AMT,  f"¥{int(iss.amount):,}"),
                (COL_TYPE, _TYPE_LABEL.get(iss.doc_type, iss.doc_type)),
                (COL_STAT, iss.status),
                (COL_MAIL, mail_addr),
                (COL_DELIVERY, self._delivery_label(getattr(iss, "mail_delivery_status", ""))),
            ]:
                item = QTableWidgetItem(val)
                if col == COL_DELIVERY and getattr(iss, "mail_delivery_message", ""):
                    item.setToolTip(iss.mail_delivery_message)
                item.setData(Qt.ItemDataRole.UserRole,     iss.id)
                item.setData(Qt.ItemDataRole.UserRole + 1, proj.project_type)
                item.setData(Qt.ItemDataRole.UserRole + 2, iss.status)
                item.setData(Qt.ItemDataRole.UserRole + 3, iss.doc_type)
                if iss.status == VOID_STATUS:
                    item.setForeground(Qt.GlobalColor.gray)
                self._table.setItem(r, col, item)

        self._table.setSortingEnabled(True)
        self._count_lbl.setText(f"{len(rows)} 件")
        self._apply_search()

    # ── 検索（クライアント側フィルタ） ───────────────────────────────

    def _apply_search(self):
        q = self._search.text().strip().lower()
        total = 0
        for r in range(self._table.rowCount()):
            if not q:
                self._table.setRowHidden(r, False)
                total += 1
                continue
            targets = []
            for col in (COL_PROJ, COL_DEST):
                it = self._table.item(r, col)
                if it:
                    targets.append(it.text().lower())
            hidden = not any(q in t for t in targets)
            self._table.setRowHidden(r, hidden)
            if not hidden:
                total += 1
        self._count_lbl.setText(f"{total} 件")

    @staticmethod
    def _delivery_label(status: str) -> str:
        return {
            "delivered": "配信済み", "pending": "確認待ち", "failed": "配信失敗",
            "quarantined": "隔離", "filteredasspam": "スパム処理",
        }.get(status or "", "未確認")

    def _refresh_delivery_status(self):
        row = self._table.currentRow()
        if row < 0:
            QMessageBox.information(self, "情報", "配信状況を確認する発行データを選択してください。")
            return
        item = self._table.item(row, COL_CHK)
        iss_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        session = get_session()
        try:
            iss = get_issuance(session, iss_id) if iss_id else None
            if not iss or not iss.mail_sent_at or not iss.mail_subject:
                QMessageBox.information(self, "情報", "この発行データには確認可能なメール送信履歴がありません。")
                return
            from app.services.m365_mail_service import get_delivery_trace
            from app.utils.app_config import (
                get_m365_client_id, get_m365_tenant_id,
                get_m365_trace_client_secret, get_m365_sender_address,
                get_m365_account_username,
            )
            sender = get_m365_sender_address() or get_m365_account_username()
            result = get_delivery_trace(
                get_m365_client_id(), get_m365_tenant_id(),
                get_m365_trace_client_secret(), sender,
                iss.recipient_email, iss.mail_subject, iss.mail_sent_at)
            iss.mail_delivery_status = result["status"]
            iss.mail_delivery_message = result.get("message", "")
            from datetime import datetime
            iss.mail_delivery_checked_at = datetime.now()
            session.commit()
        except Exception as exc:
            QMessageBox.critical(self, "配信状況の確認エラー", str(exc))
            return
        self._load()
        QMessageBox.information(
            self, "配信状況を更新しました",
            f"{self._delivery_label(result['status'])}\n\n{result.get('message', '')}")

    def _on_selection_changed(self):
        row = self._table.currentRow()
        if row < 0:
            self._btn_edit.setEnabled(False)
            return
        item = self._table.item(row, COL_CHK)
        status = item.data(Qt.ItemDataRole.UserRole + 2) if item else None
        self._btn_edit.setEnabled(status == "発行済み")

    # ── チェックされた行のissuance IDを返す ──────────────────────────

    def _checked_ids(self) -> list[int]:
        ids = []
        for r in range(self._table.rowCount()):
            if self._table.isRowHidden(r):
                continue
            item = self._table.item(r, COL_CHK)
            if item and item.checkState() == Qt.CheckState.Checked:
                ids.append(item.data(Qt.ItemDataRole.UserRole))
        return ids

    def _target_ids(self) -> list[int]:
        """チェックした行。チェックが無ければ選択中の行。"""
        ids = self._checked_ids()
        row = self._table.currentRow()
        if not ids and row >= 0 and not self._table.isRowHidden(row):
            item = self._table.item(row, COL_CHK)
            ids = [item.data(Qt.ItemDataRole.UserRole)]
        return ids

    # ── 取消 ─────────────────────────────────────────────────────────

    def _void(self):
        if not may_void():
            QMessageBox.warning(self, "取消できません", VOID_DENIED)
            return
        ids = self._target_ids()
        if not ids:
            QMessageBox.information(
                self, "未選択", "取り消す行にチェックを入れるか、行を選択してください。")
            return

        session = get_session()
        try:
            targets = [get_issuance(session, i) for i in ids]
            numbers = [t.doc_number for t in targets if t]
            total = sum(int(t.amount) for t in targets if t)
        finally:
            session.close()
        shown = "、".join(numbers[:10])
        if len(numbers) > 10:
            shown += f" ほか{len(numbers) - 10}件"
        reason, ok = QInputDialog.getMultiLineText(
            self, "取消の確認",
            f"次の{len(numbers)}件（合計 ¥{total:,}）を取り消します。\n{shown}\n\n"
            "入金の記録は削除されます。取消は元に戻せません。\n"
            "取り消す場合は、理由を入力して「OK」を押してください（必須）。")
        if not ok:
            return
        reason = " ".join(reason.split())
        if not reason:
            QMessageBox.warning(self, "取消できません",
                                "取消の理由を入力してください。")
            return

        session = get_session()
        try:
            voided = void_receipts(
                session, ids, reason, staff_id=current_user.get_id(),
                staff_name=current_user.get_name())
        except Exception as e:
            QMessageBox.warning(self, "取消できません", str(e))
            return
        finally:
            session.close()
        self._load()
        QMessageBox.information(self, "取消完了", f"{len(voided)}件を取り消しました。")

    # ── 内容修正 ─────────────────────────────────────────────────────

    def _edit_issuance(self):
        row = self._table.currentRow()
        if row < 0:
            return
        item     = self._table.item(row, COL_CHK)
        iss_id   = item.data(Qt.ItemDataRole.UserRole)
        doc_type = item.data(Qt.ItemDataRole.UserRole + 3)

        from PyQt6.QtWidgets import QDialog, QVBoxLayout
        from app.ui.issuance_counter import IssuanceCounterWidget

        dlg = QDialog(self)
        dlg.setWindowTitle("フリー発行の内容修正")
        dlg.setMinimumWidth(780)
        dlg.setMinimumHeight(560)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(0, 0, 0, 0)

        widget = IssuanceCounterWidget(doc_type=doc_type, edit_issuance_id=iss_id)
        widget.edit_completed.connect(dlg.accept)
        layout.addWidget(widget)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load()

    # ── 再発行 ───────────────────────────────────────────────────────

    def _reissue(self):
        ids = self._target_ids()
        if not ids:
            QMessageBox.information(
                self, "未選択",
                "再発行する行にチェックを入れるか、行を選択してください。")
            return

        delivery = self._delivery_combo.currentText()
        if delivery == "印刷":
            from app.utils.app_config import get_config, save_config
            cfg = get_config()
            cfg["last_reissue_receipt"] = {
                "include_copy": self._copy_chk.isChecked(),
                "a4_four_up": self._a4_chk.isChecked(),
            }
            save_config(cfg)
            if self._a4_chk.isChecked():
                # 領収書はまとめて1つのPDFにする。請求書などは下で1件ずつ出す
                receipt_ids = self._receipt_ids(ids)
                if receipt_ids:
                    if self._reissue_receipts_four_up(receipt_ids) == "cancel":
                        return
                    ids = [i for i in ids if i not in receipt_ids]
        for iss_id in ids:
            result = self._reissue_one(iss_id, delivery)
            if result == "cancel":
                break

    def _receipt_ids(self, ids: list[int]) -> list[int]:
        """ids のうち、再発行できる（取消済みでない）領収書。"""
        session = get_session()
        try:
            found = [(i, get_issuance(session, i)) for i in ids]
            return [i for i, iss in found
                    if iss and iss.doc_type == "receipt" and iss.status != VOID_STATUS]
        finally:
            session.close()

    def _reissue_receipts_four_up(self, ids: list[int]) -> str:
        """領収書をA4に4面で詰めた1つのPDFに再発行する。"ok"/"cancel"/"error"。"""
        from PyQt6.QtWidgets import QFileDialog
        from app.services.operation_log_service import add_log
        from app.services.pdf.receipt_pdf import generate_receipts_a4_pdf
        from app.services.print_service import open_pdf
        from app.utils import pdf_helpers
        session = get_session()
        try:
            issuances = [get_issuance_with_lines(session, i) for i in ids]
            issuers = {}
            for iss in issuances:
                company, _bank, seal = pdf_helpers.get_issuer_for_project(
                    session, get_project_by_id(session, iss.project_id), issuance=iss)
                if not company:
                    raise RuntimeError("発行元情報が設定されていません。")
                issuers[iss.id] = (company, seal)
            filename = (
                pdf_helpers.build_pdf_filename(issuances[0], reissue=True)
                if len(issuances) == 1
                else f"{issuances[0].doc_number}-{issuances[-1].doc_number}_A4_再発行.pdf")
            path, _ = QFileDialog.getSaveFileName(
                self, "PDFの保存先を選択",
                os.path.join(pdf_helpers.get_pdf_output_dir(), filename),
                "PDF ファイル (*.pdf)")
            if not path:
                return "cancel"
            generate_receipts_a4_pdf(
                issuances, None, path, include_copy=self._copy_chk.isChecked(),
                reissue=True, issuer_for=lambda iss: issuers[iss.id])
            for iss in issuances:
                iss.pdf_path = path
            session.commit()
            for iss in issuances:
                add_log(session, "再発行", "issuance", iss.id,
                        f"領収書 {iss.doc_number} 宛先："
                        f"{iss.recipient_organization or iss.recipient_name}")
            open_pdf(path)
            return "ok"
        except Exception as e:
            QMessageBox.critical(self, "再発行エラー", str(e))
            return "error"
        finally:
            session.close()

    def _reissue_one(self, iss_id: int, delivery: str) -> str:
        """1件再発行。"ok"/"cancel"/"error" を返す。"""
        session = get_session()
        try:
            iss = get_issuance_with_lines(session, iss_id)
            if not iss:
                QMessageBox.critical(self, "エラー", "発行データが見つかりません。")
                return "error"
            if iss.status == VOID_STATUS:
                QMessageBox.warning(
                    self, "再発行できません",
                    f"{iss.doc_number} は取消済みのため再発行できません。")
                return "error"

            from app.utils.pdf_helpers import generate_and_open
            from app.services.operation_log_service import add_log
            _lbl = "請求書" if iss.doc_type == "invoice" else "領収書"

            due_date = None
            if iss.doc_type == "invoice" and delivery != "メール送付":
                from app.ui.invoice_options_dialog import InvoiceOptionsDialog
                from PyQt6.QtWidgets import QDialog
                opts = InvoiceOptionsDialog(issued_at=iss.issued_at, parent=self)
                if opts.exec() != QDialog.DialogCode.Accepted:
                    return "cancel"
                due_date = opts.due_date()
            elif iss.doc_type == "invoice":
                # メール送付時は project.due_date をそのまま使用
                _proj = get_project_by_id(session, iss.project_id)
                due_date = _proj.due_date if _proj else None

            _proj = get_project_by_id(session, iss.project_id)

            if delivery == "メール送付":
                # PDF を一時ファイルとして生成してメール送信
                import tempfile
                _tmp = tempfile.NamedTemporaryFile(
                    suffix=".pdf", delete=False,
                    prefix=f"{iss.doc_number}_再発行_")
                _tmp_path = _tmp.name
                _tmp.close()
                generate_and_open(iss, session, reissue=True, due_date=due_date,
                                  save_path=_tmp_path, project=_proj,
                                  open_file=False,
                                  receipt_include_copy=iss.doc_type != "receipt")
                add_log(session, "再発行", "issuance", iss.id,
                        f"{_lbl} {iss.doc_number} 宛先：{iss.recipient_organization or iss.recipient_name}")
                self._send_reissue_email(session, iss, _tmp_path)
            else:
                from PyQt6.QtWidgets import QFileDialog
                from app.utils.pdf_helpers import get_pdf_output_dir
                _out_dir = get_pdf_output_dir()
                from app.utils.pdf_helpers import build_pdf_filename
                _default_name = os.path.join(
                    _out_dir, build_pdf_filename(iss, reissue=True))
                _save_path, _ = QFileDialog.getSaveFileName(
                    self, "PDFの保存先を選択", _default_name, "PDF ファイル (*.pdf)"
                )
                if not _save_path:
                    return "cancel"
                generate_and_open(iss, session, reissue=True, due_date=due_date,
                                  save_path=_save_path, project=_proj,
                                  receipt_include_copy=self._copy_chk.isChecked())
                add_log(session, "再発行", "issuance", iss.id,
                        f"{_lbl} {iss.doc_number} 宛先：{iss.recipient_organization or iss.recipient_name}")
            return "ok"
        except Exception as e:
            QMessageBox.critical(self, "再発行エラー", str(e))
            return "error"
        finally:
            session.close()

    def _send_reissue_email(self, session, iss, pdf_path: str):
        from PyQt6.QtCore import QThread
        from PyQt6.QtWidgets import QApplication, QDialog, QInputDialog, QProgressDialog
        from app.services.email_service import (
            get_issuance_email_context,
            prepare_issuance_email,
            validate_email_addr,
        )
        from app.services.operation_log_service import add_log
        from app.ui.invoice_mail_confirm_dialog import InvoiceMailConfirmDialog
        from app.ui.m365_mail_worker import M365MailWorker
        from app.utils.app_config import get_m365_client_id, get_m365_tenant_id

        client_id = get_m365_client_id()
        tenant_id = get_m365_tenant_id()
        if not client_id or not tenant_id:
            QMessageBox.critical(
                self, "設定エラー",
                "Microsoft 365 の Client ID / Tenant ID が設定されていません。\n"
                "設定 → メール送信設定から入力してください。")
            return

        _lbl = "請求書" if iss.doc_type == "invoice" else "領収書"

        to_addr = subject = body_html = ""
        try:
            to_addr, subject, body_html, _ = prepare_issuance_email(session, iss)
        except ValueError:
            pass

        if not to_addr:
            name = iss.recipient_organization or iss.recipient_name or ""
            text, ok = QInputDialog.getText(
                self, "送信先メールアドレス",
                f"{name} の送信先メールアドレスを入力してください：")
            if not ok or not text.strip():
                return
            try:
                to_addr = validate_email_addr(text.strip())
            except ValueError as e:
                QMessageBox.critical(self, "入力エラー", str(e))
                return
            try:
                _, subject, body_html, _ = prepare_issuance_email(
                    session, iss, to_addr=to_addr)
            except ValueError as e:
                QMessageBox.critical(self, "エラー", str(e))
                return
            iss.recipient_email = to_addr
            session.commit()

        dlg = InvoiceMailConfirmDialog(
            self,
            to_recipients=[to_addr],
            subject=subject,
            body_html=body_html,
            pdf_path=pdf_path,
            invoice_no=iss.doc_number,
            customer_name=(iss.recipient_organization or iss.recipient_name or ""),
            amount_text=f"¥{iss.amount:,}" if iss.amount else "",
            template_kind=iss.doc_type,
            template_context=get_issuance_email_context(session, iss),
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        to_recipients = dlg.to_recipients()
        cc_recipients = dlg.cc_recipients()
        bcc_recipients = dlg.bcc_recipients()
        to_addr = to_recipients[0]
        subject = dlg.subject()
        body_html = dlg.body_html()
        iss.recipient_email = to_addr
        session.commit()

        thread = QThread(self)
        worker = M365MailWorker(
            client_id, tenant_id, to_recipients, subject, body_html, pdf_path,
            cc_recipients=cc_recipients or None,
            bcc_recipients=bcc_recipients or None)
        worker.moveToThread(thread)
        prog = QProgressDialog(f"送信中（{iss.doc_number}）…", None, 0, 0, self)
        prog.setWindowTitle("メール送信")
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.show()
        _result: dict = {}

        def _on_done(r, _r=_result, _t=thread):
            _r["ok"] = r
            _t.quit()

        def _on_err(msg, _r=_result, _t=thread):
            _r["err"] = msg
            _t.quit()

        worker.finished.connect(_on_done)
        worker.failed.connect(_on_err)
        thread.started.connect(worker.run)
        thread.finished.connect(prog.close)
        thread.finished.connect(thread.deleteLater)
        thread.start()
        while thread.isRunning():
            QApplication.processEvents()

        if "ok" in _result:
            from datetime import datetime
            iss.mail_subject = subject
            iss.mail_sent_at = datetime.now()
            iss.mail_delivery_status = "pending"
            iss.mail_delivery_message = "Microsoft 365の配信結果を確認してください。"
            iss.mail_delivery_checked_at = None
            session.commit()
            add_log(session, "メール送信", "issuance", iss.id,
                    f"{_lbl} {iss.doc_number} 再発行 → "
                    f"{', '.join(to_recipients)}")
            QMessageBox.information(
                self, "送信完了",
                f"{_lbl}（再発行）をメールで送信しました。\n"
                f"宛先：{', '.join(to_recipients)}")
        else:
            err_msg = _result.get("err", "不明なエラー")
            add_log(session, "メール送信失敗", "issuance", iss.id,
                    f"{_lbl} {iss.doc_number} 再発行：{err_msg}")
            QMessageBox.critical(self, "送信失敗",
                                 f"メール送信に失敗しました。\n{err_msg}")
