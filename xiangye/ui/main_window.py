"""主窗口：左侧导航 + 七个页面。窗口重新激活时重算计时并补扫收件箱。"""

import time
from pathlib import Path
from typing import Callable, Optional

from PyQt5.QtCore import QEvent, Qt, QTimer
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QShortcut,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from ..auth.service import AuthService
from ..auth.session import AuthSession, AuthState
from ..core.dates import local_date_of
from ..core.money import format_hours
from ..data.crypto import FieldCipher
from ..data.db import Database
from ..data.repositories.ledger import time_asset_balance, upsert_reminder
from ..data.repositories.sessions import get_active_session, preview_focused_ms
from ..data.services.boot import AppSettings, load_settings
from ..data.services.inbox import sweep_inbox
from ..sync import SyncError, SyncService
from .auth import AuthPanel
from .pages.focus import FocusPage
from .pages.inbox import InboxPage
from .pages.ledger import LedgerPage
from .pages.report import ReportPage
from .pages.rules import RulesPage
from .pages.settings import SettingsPage
from .pages.today import TodayPage
from .shortcuts import ShortcutHelpDialog
from .theme import COLORS
from .widgets import GhostButton, Muted, Tiny

NAV_ITEMS = ["今日", "专注", "记账", "周报", "收件箱", "规则", "设置"]


class MainWindow(QMainWindow):
    def __init__(
        self,
        db: Database,
        settings: AppSettings,
        data_dir: Path,
        app_version: str = "0.1.0",
        auth_service: Optional[AuthService] = None,
        auth_session: Optional[AuthSession] = None,
    ):
        super().__init__()
        self.db = db
        self.settings = settings
        self.data_dir = Path(data_dir)
        self.app_version = app_version
        self.auth_service = auth_service
        self.session = auth_session or AuthSession()
        self.sync_service = SyncService(db) if auth_service is not None else None
        self._sync_busy = False
        self.lock_panel: Optional[AuthPanel] = None
        self._undo_button: Optional[QPushButton] = None
        self._last_today = local_date_of(self.now_ms(), settings.tz_offset_minutes)

        self.setWindowTitle("向野 · 本地成长记录")
        self.resize(1180, 800)
        self.setMinimumSize(1000, 680)

        root = QWidget()
        root.setObjectName("root")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_sidebar())

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.root_stack = QStackedWidget()
        self.root_stack.addWidget(root)
        self.setCentralWidget(self.root_stack)

        self.pages = {
            "今日": TodayPage(self),
            "专注": FocusPage(self),
            "记账": LedgerPage(self),
            "周报": ReportPage(self),
            "收件箱": InboxPage(self),
            "规则": RulesPage(self),
            "设置": SettingsPage(self),
        }
        for name in NAV_ITEMS:
            self.stack.addWidget(self.pages[name])

        self.setStatusBar(QStatusBar())
        self.status("本地运行 · 数据只在这台电脑上")

        self._focus_reminder_timer = QTimer(self)
        self._focus_reminder_timer.setInterval(30_000)
        self._focus_reminder_timer.timeout.connect(self.check_focus_reminders)
        self._focus_reminder_timer.start()

        if auth_service is not None:
            self.lock_panel = AuthPanel(auth_service, self.session, mode="login")
            self.lock_panel.authenticated.connect(self._on_authenticated)
            self.root_stack.addWidget(self.lock_panel)

        self._install_shortcuts()
        self._install_idle_guard()
        self._install_sync_timer()
        self.refresh_all()
        self.navigate(0)

    # ---------- 布局 ----------
    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(196)
        box = QVBoxLayout(sidebar)
        box.setContentsMargins(16, 24, 16, 18)
        box.setSpacing(4)

        title = QLabel("向野")
        title.setStyleSheet("font-size: 22px; font-weight: 300; letter-spacing: 3px;")
        box.addWidget(title)
        box.addWidget(Tiny("本地账号 · 端到端加密同步"))
        box.addSpacing(20)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for index, name in enumerate(NAV_ITEMS):
            button = QPushButton(name)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.nav_group.addButton(button, index)
            box.addWidget(button)
        self.nav_group.buttonClicked[int].connect(self.navigate)

        box.addStretch(1)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet(f"background: {COLORS['line']}; max-height: 1px;")
        box.addWidget(line)
        box.addSpacing(8)

        self.balance_label = QLabel("时间资产 —")
        self.balance_label.setStyleSheet(f"color: {COLORS['accent']}; font-size: 12px;")
        box.addWidget(self.balance_label)
        box.addWidget(Tiny("Ctrl+N 记一笔 · F1 快捷键"))
        return sidebar

    def _install_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.open_quick_entry)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_all)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self._export_guarded)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=lambda: self.lock("manual"))
        QShortcut(QKeySequence("F1"), self, activated=self.show_shortcuts)
        for index in range(len(NAV_ITEMS)):
            QShortcut(
                QKeySequence(f"Ctrl+{index + 1}"),
                self,
                activated=lambda i=index: self.navigate(i),
            )

    def _install_idle_guard(self) -> None:
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(15_000)
        self._idle_timer.timeout.connect(self._check_idle)
        self._idle_timer.start()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    _ACTIVITY_EVENTS = (QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.Wheel, QEvent.MouseMove)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt 命名
        if event.type() in self._ACTIVITY_EVENTS and self.session.is_active:
            self.session.touch(self.now_ms())
        return super().eventFilter(obj, event)

    # ---------- 登录态守卫 ----------
    def ensure_unlocked(self) -> bool:
        """所有触达数据的入口先过这里；锁定时只显示锁屏层。"""
        if self.lock_panel is None:
            return True
        if self.session.is_active:
            self.session.touch(self.now_ms())
            return True
        self._show_lock()
        return False

    def show_shortcuts(self) -> None:
        if not self.ensure_unlocked():
            return
        ShortcutHelpDialog(self).exec_()

    def lock(self, reason: str = "manual") -> None:
        if self.lock_panel is None:
            return
        self.session.lock(self.now_ms(), reason)
        self.db.cipher = None
        self.pages["专注"].timer.stop()
        self._show_lock()

    def sign_out(self) -> None:
        if self.lock_panel is None:
            return
        self.session.sign_out()
        self.db.cipher = None
        self.pages["专注"].timer.stop()
        self._show_lock()

    def _show_lock(self) -> None:
        if self.lock_panel is None:
            return
        mode = {
            AuthState.EXPIRED: "expired",
            AuthState.SIGNED_OUT: "signed_out",
            AuthState.LOCKED: "locked",
        }.get(self.session.state, "login")
        self.lock_panel.set_mode(mode)
        self.root_stack.setCurrentWidget(self.lock_panel)
        self.statusBar().setVisible(False)
        self.setWindowTitle("向野 · 已锁定")

    def _check_idle(self) -> bool:
        if not self.session.idle_expired(self.now_ms()):
            return False
        self.lock("idle")
        return True

    # ---------- 加密文件同步 ----------
    def _install_sync_timer(self) -> None:
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(60_000)
        self._sync_timer.timeout.connect(self._auto_sync_tick)
        self._sync_timer.start()

    def _auto_sync_tick(self) -> None:
        service = self.sync_service
        if service is None or self._sync_busy or not self.session.is_active:
            return
        if QApplication.activeModalWidget() is not None:
            return
        try:
            config = service.load_config()
        except SyncError:
            return
        if config is None or config.auto_minutes <= 0:
            return
        if not service.has_saved_passphrase():
            return
        if self.now_ms() - service.last_sync_at() < config.auto_minutes * 60_000:
            return
        self.run_sync()

    def run_sync(self, passphrase: Optional[str] = None) -> bool:
        """主线程同步：进度回调里 processEvents 保持界面可响应。"""
        if not self.ensure_unlocked():
            return False
        service = self.sync_service
        if service is None:
            self.status("未启用同步。")
            return False
        if self._sync_busy:
            self.status("同步正在进行中。")
            return False
        self._sync_busy = True
        self._sync_cancel = False
        self._sync_timer.stop()
        cancel_button = GhostButton("取消同步")
        cancel_button.setFixedHeight(24)
        cancel_button.clicked.connect(self._cancel_sync)
        self.statusBar().addPermanentWidget(cancel_button)
        try:

            def progress(phase: str, done: int, total: int) -> None:
                label = "下载并校验" if phase == "download" else "加密上传"
                percent = f" {done * 100 // total}%" if total else ""
                self.status(f"正在{label}{percent}")
                QApplication.processEvents()

            result = service.sync(
                passphrase=passphrase,
                progress=progress,
                cancelled=lambda: self._sync_cancel,
            )
        except SyncError as exc:
            if exc.code == "cancelled":
                self.status("同步已取消；已合并的数据会保留。")
            else:
                service.record_failure(exc)
                self.status(f"同步失败：{exc.message}")
            return False
        except Exception as exc:  # noqa: BLE001 - 失败必须在界面上可见
            self.status(f"同步失败：{exc}")
            return False
        finally:
            self.statusBar().removeWidget(cancel_button)
            cancel_button.deleteLater()
            self._sync_busy = False
            self._sync_timer.start()
        self.status(f"同步完成：{result.summary}")
        self.refresh_all()
        return True

    def _cancel_sync(self) -> None:
        self._sync_cancel = True
        self.status("正在取消同步…")

    def open_sync_settings(self) -> None:
        if not self.ensure_unlocked():
            return
        from .sync import SyncDialog

        dialog = SyncDialog(self.sync_service, self)
        dialog.synced.connect(lambda: self.refresh_all())
        dialog.exec_()
        self.pages["设置"].reload()

    def _on_authenticated(self, key, username) -> None:
        self.session.activate(key, username, self.now_ms())
        self.db.cipher = FieldCipher(key)
        self.root_stack.setCurrentIndex(0)
        self.statusBar().setVisible(True)
        self.setWindowTitle("向野 · 本地成长记录")
        self.status(f"已解锁 · {username}")
        self.refresh_all()

    def _export_guarded(self) -> None:
        if not self.ensure_unlocked():
            return
        self.pages["设置"]._export()

    # ---------- 通用能力 ----------
    def navigate(self, index: int) -> bool:
        if index < 0 or index >= len(NAV_ITEMS):
            return False
        if not self.ensure_unlocked():
            return False
        self.stack.setCurrentIndex(index)
        button = self.nav_group.button(index)
        if button is not None:
            button.setChecked(True)
        page = self.pages[NAV_ITEMS[index]]
        page.reload()
        return True

    def now_ms(self) -> int:
        return int(time.time() * 1000)

    def check_focus_reminders(self) -> None:
        """专注提醒只在程序运行时检查；到点写收件箱，不弹催促窗。"""
        if self.db.cipher is None:
            return
        session = get_active_session(self.db)
        if session is None or session.state not in ("running", "paused"):
            return
        now = self.now_ms()
        created = False
        if session.remind_start:
            target = (
                f"目标 {session.target_ms // 60_000} 分钟"
                if session.target_ms
                else "未设目标时长"
            )
            if upsert_reminder(
                self.db,
                {
                    "kind": "focus.start",
                    "severity": "low",
                    "ref_type": "focus_session",
                    "ref_id": session.id,
                    "title": "专注已开始",
                    "body": f"这一轮{target}。提醒只在程序运行时出现。",
                    "period_key": "start",
                },
                now,
            ):
                created = True
                self.status("专注提醒已写入收件箱。")
        if session.remind_end and session.target_ms:
            focused = preview_focused_ms(session, now)
            if focused >= session.target_ms:
                if upsert_reminder(
                    self.db,
                    {
                        "kind": "focus.target",
                        "severity": "normal",
                        "ref_type": "focus_session",
                        "ref_id": session.id,
                        "title": "到了这一轮的目标时长",
                        "body": f"已专注约 {focused // 60_000} 分钟，可以结束，也可以继续。",
                        "period_key": "target",
                    },
                    now,
                ):
                    created = True
                    self.status("目标时长提醒已写入收件箱。")
        if created:
            self.pages["收件箱"].reload()

    def reload_settings(self) -> None:
        self.settings = load_settings(self.db)

    def refresh_all(self) -> bool:
        if not self.ensure_unlocked():
            return False
        self.reload_settings()
        for page in self.pages.values():
            try:
                page.reload()
            except Exception as exc:  # noqa: BLE001 - 单页失败不应拖垮整窗
                self.status(f"页面刷新失败：{exc}")
        self.balance_label.setText(f"时间资产 {format_hours(time_asset_balance(self.db))}")
        return True

    def status(self, text: str, undo: Optional[Callable[[], None]] = None) -> None:
        self.statusBar().showMessage(text, 9000)
        if self._undo_button is not None:
            self.statusBar().removeWidget(self._undo_button)
            self._undo_button.deleteLater()
            self._undo_button = None
        if undo is not None:
            button = GhostButton("撤销")
            button.setFixedHeight(24)
            button.clicked.connect(lambda: self._run_undo(undo))
            self.statusBar().addPermanentWidget(button)
            self._undo_button = button

    def _run_undo(self, callback: Callable[[], None]) -> None:
        if self._undo_button is not None:
            self.statusBar().removeWidget(self._undo_button)
            self._undo_button.deleteLater()
            self._undo_button = None
        callback()

    def open_quick_entry(self) -> None:
        if not self.navigate(NAV_ITEMS.index("记账")):
            return
        self.pages["记账"].open_dialog()

    # ---------- 窗口激活 ----------
    def changeEvent(self, event):  # noqa: N802 - Qt 命名
        super().changeEvent(event)
        if event.type() == event.ActivationChange and self.isActiveWindow():
            self.on_activated()

    def on_activated(self) -> None:
        if self._check_idle():
            return
        self.pages["专注"].on_window_activated()
        today = local_date_of(self.now_ms(), self.settings.tz_offset_minutes)
        if today != self._last_today:
            self._last_today = today
            sweep_inbox(
                self.db,
                today,
                self.now_ms(),
                self.settings.tz_offset_minutes,
                self.settings.week_budget_cents,
                self.settings.focus_goal_ms,
            )
            self.refresh_all()

    def closeEvent(self, event):  # noqa: N802
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._idle_timer.stop()
        self._sync_timer.stop()
        try:
            self.db.close()
        finally:
            super().closeEvent(event)
