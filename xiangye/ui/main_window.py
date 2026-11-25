"""主窗口：左侧导航 + 七个页面。窗口重新激活时重算计时并补扫收件箱。"""

import time
from pathlib import Path
from typing import Callable, Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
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

from ..core.dates import local_date_of
from ..core.money import format_hours
from ..data.db import Database
from ..data.repositories.ledger import time_asset_balance
from ..data.services.boot import AppSettings, load_settings
from ..data.services.inbox import sweep_inbox
from .pages.focus import FocusPage
from .pages.inbox import InboxPage
from .pages.ledger import LedgerPage
from .pages.report import ReportPage
from .pages.rules import RulesPage
from .pages.settings import SettingsPage
from .pages.today import TodayPage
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
    ):
        super().__init__()
        self.db = db
        self.settings = settings
        self.data_dir = Path(data_dir)
        self.app_version = app_version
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
        self.setCentralWidget(root)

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

        self._install_shortcuts()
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
        box.addWidget(Tiny("本地 · 无账号 · 无同步"))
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
        box.addWidget(Tiny("Ctrl+N 记一笔 · F5 刷新"))
        return sidebar

    def _install_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.open_quick_entry)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_all)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=lambda: self.pages["设置"]._export())
        for index in range(len(NAV_ITEMS)):
            QShortcut(
                QKeySequence(f"Ctrl+{index + 1}"),
                self,
                activated=lambda i=index: self.navigate(i),
            )

    # ---------- 通用能力 ----------
    def navigate(self, index: int) -> None:
        if index < 0 or index >= len(NAV_ITEMS):
            return
        self.stack.setCurrentIndex(index)
        button = self.nav_group.button(index)
        if button is not None:
            button.setChecked(True)
        page = self.pages[NAV_ITEMS[index]]
        page.reload()

    def now_ms(self) -> int:
        return int(time.time() * 1000)

    def reload_settings(self) -> None:
        self.settings = load_settings(self.db)

    def refresh_all(self) -> None:
        self.reload_settings()
        for page in self.pages.values():
            try:
                page.reload()
            except Exception as exc:  # noqa: BLE001 - 单页失败不应拖垮整窗
                self.status(f"页面刷新失败：{exc}")
        self.balance_label.setText(f"时间资产 {format_hours(time_asset_balance(self.db))}")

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
        self.navigate(NAV_ITEMS.index("记账"))
        self.pages["记账"].open_dialog()

    # ---------- 窗口激活 ----------
    def changeEvent(self, event):  # noqa: N802 - Qt 命名
        super().changeEvent(event)
        if event.type() == event.ActivationChange and self.isActiveWindow():
            self.on_activated()

    def on_activated(self) -> None:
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
        try:
            self.db.close()
        finally:
            super().closeEvent(event)
