# app/ui/main_window.py
from PyQt6.QtWidgets import (
    QDialog, QMainWindow, QStackedWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QMessageBox, QApplication,
)
from PyQt6.QtGui import QAction, QGuiApplication
from PyQt6.QtCore import QTimer
from app.utils.external_open import open_external
from app.utils.applog import get_logger

_log = get_logger(__name__)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("商工会議所請求書・領収書発行システム")
        _screen = QApplication.primaryScreen()
        _avail = _screen.availableGeometry() if _screen else None
        _avail_w = _avail.width() if _avail else 1200
        _avail_h = _avail.height() if _avail else 800
        self.resize(min(1120, _avail_w), min(760, _avail_h))
        self.setMinimumSize(900, 600)
        self._manual_pane_override = False
        self._placement_checked = False
        self._setup_menu()
        self._build_nav()
        self._setup_statusbar()
        QTimer.singleShot(0, self._run_auto_backup)

    def showEvent(self, event):
        super().showEvent(event)
        # Windows can restore a stale placement from a disconnected monitor.
        # Run after the native frame is created so frameGeometry() is accurate.
        if not self._placement_checked:
            self._placement_checked = True
            QTimer.singleShot(0, self._ensure_visible)

    def _ensure_visible(self):
        """Keep the startup window inside a currently available screen."""
        if not self.isVisible():
            return

        screens = QGuiApplication.screens()
        if not screens:
            return

        frame = self.frameGeometry()
        screen = QGuiApplication.screenAt(frame.center())
        if screen is None:
            # The saved center may be on a disconnected display.
            screen = QGuiApplication.primaryScreen() or screens[0]
        available = screen.availableGeometry()

        # A saved size can also be too large after a DPI/display change.
        width = min(frame.width(), available.width())
        height = min(frame.height(), available.height())
        min_width = min(self.minimumWidth(), available.width())
        min_height = min(self.minimumHeight(), available.height())
        if self.minimumWidth() != min_width or self.minimumHeight() != min_height:
            self.setMinimumSize(min_width, min_height)
        if width != frame.width() or height != frame.height():
            self.resize(max(width, min_width), max(height, min_height))
            frame = self.frameGeometry()

        x = max(available.left(), min(frame.left(), available.right() - frame.width() + 1))
        y = max(available.top(), min(frame.top(), available.bottom() - frame.height() + 1))
        if frame.left() != x or frame.top() != y:
            self.move(x, y)

    def _setup_menu(self):
        menubar = self.menuBar()

        # ファイルメニュー
        file_menu = menubar.addMenu("ファイル")
        act_staff = QAction("担当者を変更...", self)
        act_staff.triggered.connect(self._change_staff)
        file_menu.addAction(act_staff)
        file_menu.addSeparator()
        act_db = QAction("初期設定（DB接続設定）...", self)
        act_db.triggered.connect(self._open_db_settings)
        file_menu.addAction(act_db)
        file_menu.addSeparator()
        act_exit = QAction("終了", self)
        act_exit.setShortcut("Alt+F4")
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        # ヘルプメニュー
        help_menu = menubar.addMenu("ヘルプ")
        act_manual = QAction("使い方マニュアル", self)
        act_manual.triggered.connect(self._open_manual)
        help_menu.addAction(act_manual)
        help_menu.addSeparator()
        act_about = QAction("バージョン情報", self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

    def _open_manual(self):
        import sys
        from pathlib import Path
        if getattr(sys, "frozen", False):
            base = Path(sys._MEIPASS)
        else:
            base = Path(__file__).parent.parent.parent
        manual = base / "docs" / "manual" / "manual.html"
        if manual.exists():
            open_external(str(manual))
        else:
            QMessageBox.warning(self, "マニュアル", f"マニュアルファイルが見つかりません:\n{manual}")

    def _build_nav(self):
        """左ナビゲーション + QStackedWidget を構築する。

        ページ本体は従来のタブウィジェットをそのまま流用する。QStackedWidget は
        ページ切替時に QShowEvent を発行するため、各ページの showEvent による
        自動リロードは従来どおり機能する（ページ自体の生成が遅延されるだけで、
        生成された後の挙動は変わらない）。
        """
        from app.ui.nav_shell import (
            NavRail, PageShell, COMPACT_THRESHOLD,
            GLYPH_DOCUMENT, GLYPH_LIST, GLYPH_MONEY, GLYPH_PRINT, GLYPH_EDIT,
            GLYPH_LIBRARY, GLYPH_MAIL, GLYPH_SETTINGS,
        )
        from app.ui.counter_issuance_tab import CounterIssuanceTab
        from app.ui.batch_issuance_tab import BatchIssuanceTab
        from app.ui.payment_dialog import PaymentManagementWidget
        from app.ui.label_issuance_tab import LabelIssuanceTab
        from app.ui.reissue_tab import ReissueWidget
        from app.ui.settings_tab import MasterTab, SettingsTab
        from app.ui.email_settings import EmailTemplateWidget
        from app.ui.update_banner import UpdateBanner

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._banner = UpdateBanner(self)
        outer.addWidget(self._banner)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        # (見出し, グリフ, ページ本体) — 最後の「設定」はペイン下部に分離配置する
        pages = [
            ("単発発行",           GLYPH_DOCUMENT, CounterIssuanceTab),
            ("まとめて発行",       GLYPH_LIST,     BatchIssuanceTab),
            ("入金管理",           GLYPH_MONEY,    PaymentManagementWidget),
            ("宛名ラベル発行",     GLYPH_PRINT,    LabelIssuanceTab),
            ("修正・再発行",       GLYPH_EDIT,     ReissueWidget),
            ("登録・マスタ",       GLYPH_LIBRARY,  MasterTab),
            ("メールテンプレート", GLYPH_MAIL,     EmailTemplateWidget),
            ("設定",               GLYPH_SETTINGS, SettingsTab),
        ]

        self._nav = NavRail([(title, glyph) for title, glyph, _ in pages],
                            footer_count=1)
        body.addWidget(self._nav)

        # 既定表示の1ページ目だけをその場で作り、残りは選択されるまで作らない。
        # 表示していないページの初期化（DB問い合わせ・外部ライブラリ初期化など）が
        # 起動時間に乗ってしまっていたため。
        self._page_factories: dict[int, type[QWidget]] = {}
        self._stack = QStackedWidget()
        for index, (title, _glyph, factory) in enumerate(pages):
            if index == 0:
                content = factory()
            else:
                content = QWidget()
                self._page_factories[index] = factory
            self._stack.addWidget(PageShell(title, content))
        self._stack.setCurrentIndex(0)
        body.addWidget(self._stack, 1)

        self._compact_threshold = COMPACT_THRESHOLD
        self._nav.currentChanged.connect(self._on_nav_changed)
        self._nav.toggleRequested.connect(self._toggle_pane)

    def _on_nav_changed(self, index: int):
        factory = self._page_factories.pop(index, None)
        if factory is not None:
            self._stack.widget(index).set_content(factory())
        self._stack.setCurrentIndex(index)

    def _toggle_pane(self):
        """ハンバーガーボタンによる手動切替。以降は自動切替を抑止する。"""
        self._manual_pane_override = True
        self._nav.set_compact(not self._nav.is_compact())

    def resizeEvent(self, event):
        # NavigationView の Auto 相当：幅 1008px を境に展開／折りたたみを切り替える
        super().resizeEvent(event)
        if not self._manual_pane_override and hasattr(self, "_nav"):
            self._nav.set_compact(self.width() < self._compact_threshold)

    def _setup_statusbar(self):
        from app.version import __version__
        from app.utils import current_user
        sb = self.statusBar()  # 見た目は theme.py の QStatusBar 定義に従う
        # ログイン中ユーザー名
        user_name = current_user.get_name()
        if user_name:
            self._user_lbl = QLabel(f"👤 {user_name}")
            self._user_lbl.setStyleSheet("color: #475569; font-size: 12px; padding: 0 8px;")
            sb.addPermanentWidget(self._user_lbl)
        # テスト送信モードの切り忘れを防ぐため、オンの間は赤字で出し続ける。
        # 設定は別の画面で切り替わるので、数秒ごとに読み直す
        self._test_mode_label = QLabel("")
        self._test_mode_label.setStyleSheet(
            "color: white; background: #DC2626; font-weight: bold;"
            " font-size: 12px; padding: 0 8px; border-radius: 3px;")
        sb.addPermanentWidget(self._test_mode_label)
        self._refresh_test_mode_label()
        self._test_mode_timer = QTimer(self)
        self._test_mode_timer.timeout.connect(self._refresh_test_mode_label)
        self._test_mode_timer.start(3000)
        self._approval_button = QPushButton()
        self._approval_button.clicked.connect(self._open_approvals)
        sb.addPermanentWidget(self._approval_button)
        self._refresh_approval_count()
        self._approval_timer = QTimer(self)
        self._approval_timer.timeout.connect(self._refresh_approval_count)
        self._approval_timer.start(30000)
        ver_lbl = QLabel(f"v{__version__}")
        ver_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; padding: 0 8px;")
        sb.addPermanentWidget(ver_lbl)
        sb.showMessage("準備完了")

    def _refresh_approval_count(self):
        """自分が承認する依頼の件数を出す。"""
        from app.database.connection import get_session
        from app.services import approval_service
        from app.utils import current_user
        try:
            session = get_session()
            try:
                count = len(approval_service.pending_for(session, current_user.get_id()))
            finally:
                session.close()
        except Exception:
            _log.warning("承認待ちの件数を取得できません", exc_info=True)
            return
        self._approval_button.setText(f"承認待ち {count}件" if count else "承認の状況")
        self._approval_button.setStyleSheet(
            "background: #D97706; color: white; font-weight: bold;" if count else "")

    def _open_approvals(self):
        from app.ui.approvals_dialog import ApprovalsDialog
        ApprovalsDialog(self).exec()
        self._refresh_approval_count()

    def _refresh_test_mode_label(self):
        from app.utils.app_config import get_m365_test_mode, get_m365_test_recipient
        on = get_m365_test_mode()
        if on:
            self._test_mode_label.setText(
                f"テスト送信モード（メールはすべて {get_m365_test_recipient()} へ）")
        self._test_mode_label.setVisible(on)

    def _run_auto_backup(self):
        from pathlib import Path
        from app.services.backup_service import auto_backup_if_needed
        try:
            path = auto_backup_if_needed()
            if path:
                self.statusBar().showMessage(
                    f"自動バックアップ完了: {Path(path).name}", 5000
                )
        except Exception:
            # 自動バックアップ失敗で起動を止めない。原因はログに残す。
            _log.warning("自動バックアップに失敗", exc_info=True)

    def _change_staff(self):
        from app.ui.login_dialog import LoginDialog
        from app.utils import current_user

        if LoginDialog(self).exec() != QDialog.DialogCode.Accepted:
            return
        self._user_lbl.setText(f"👤 {current_user.get_name()}")
        self._refresh_approval_count()
        # 表示中の画面の発行・取消ボタンを、新しい担当者の権限に合わせる
        page = self._stack.currentWidget()
        page.hide()
        page.show()
        QMessageBox.information(
            self,
            "担当者の変更",
            "担当者を変更しました。\n管理者向け画面の表示は次回起動時に反映されます。",
        )

    def _open_db_settings(self):
        from app.ui.first_run_wizard import FirstRunWizard
        dlg = FirstRunWizard(parent=self, is_initial_setup=False)
        dlg.exec()

    def _show_about(self):
        from app.version import __version__
        QMessageBox.about(
            self,
            "バージョン情報",
            f"<b>CCI請求書システム</b><br>"
            f"バージョン {__version__}<br><br>"
            f"商工会議所向け請求書・領収書発行システムです。",
        )
