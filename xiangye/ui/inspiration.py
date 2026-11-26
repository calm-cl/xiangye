"""灵感相关对话框：手动粘贴、今天做一件、灵感库抽屉。"""

import time
from typing import List, Optional, Tuple
from urllib.parse import urlsplit

from PyQt5.QtCore import QUrl, Qt, pyqtSignal
from PyQt5.QtGui import QDesktopServices, QKeySequence
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QShortcut,
    QVBoxLayout,
    QWidget,
)

from ..data.db import Database
from ..data.repositories.habits import list_habits, list_templates
from ..data.repositories.inspiration import (
    InspirationTask,
    SavedInspiration,
    cache_manual_items,
    create_task,
    list_saved,
)
from ..inspiration.builtin import source_by_id
from ..inspiration.sources import (
    list_source_configs,
    load_interval,
    save_interval,
    set_source_enabled,
)
from .ime import install_line_submit, install_multiline_submit
from .shortcuts import tooltip
from .theme import COLORS
from .widgets import GhostButton, H2, H3, Muted, PrimaryButton, Row, Tiny


def _fmt_date(ms: int) -> str:
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000))
    except (OSError, ValueError):
        return "—"


class ManualPasteDialog(QDialog):
    """P0 唯一的内容入口：手动粘贴。普通 Enter 换行，Ctrl+Enter 加入。"""

    def __init__(self, db: Database, now_fn, parent=None):
        super().__init__(parent)
        self.db = db
        self.now_fn = now_fn
        self.written = 0
        self.setWindowTitle("手动粘贴热点")
        self.resize(580, 430)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(H2("手动粘贴热点"))
        layout.addWidget(
            Muted("一行一条：标题 | 链接。只有标题也可以。只存标题、链接、来源与抓取时间，不抓正文和图片。")
        )
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("例如：\n某篇值得读的文章 | https://example.com/post\n只有标题的一条")
        self.text.setFixedHeight(190)
        layout.addWidget(self.text)

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
        self.error.hide()
        layout.addWidget(self.error)

        actions = Row(spacing=8)
        actions.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        self.save_button = PrimaryButton(tooltip("加入灵感", "Ctrl+Enter"))
        self.save_button.setEnabled(False)
        actions.add(cancel)
        actions.add(self.save_button)
        layout.addWidget(actions)

        self.save_button.clicked.connect(self._submit)
        install_multiline_submit(self, self.text, self.save_button, self._submit)
        self.text.setFocus()

    def _parse(self) -> Tuple[List[Tuple[str, str]], Optional[str]]:
        entries: List[Tuple[str, str]] = []
        for index, raw in enumerate(self.text.toPlainText().splitlines(), start=1):
            line = raw.strip()
            if not line:
                continue
            if "|" in line:
                title, _, url = line.partition("|")
            else:
                title, url = line, ""
            title, url = title.strip(), url.strip()
            if not title:
                return [], f"第 {index} 行缺少标题。"
            if url:
                parts = urlsplit(url)
                if parts.scheme not in ("http", "https") or not parts.netloc:
                    return [], f"第 {index} 行的链接不是 http/https 地址。"
            entries.append((title, url))
        if not entries:
            return [], "先输入至少一条内容。"
        return entries, None

    def _submit(self) -> None:
        if not self.text.toPlainText().strip():
            return
        entries, error = self._parse()
        if error:
            self.error.setText(error)
            self.error.show()
            return
        self.error.hide()
        self.written = cache_manual_items(self.db, entries, self.now_fn())
        self.accept()


class InspirationTaskDialog(QDialog):
    """把一条灵感安排到今天，可挂到习惯或场景模板。"""

    def __init__(
        self,
        db: Database,
        title: str,
        local_date: str,
        now_fn,
        saved_id: Optional[str] = None,
        item_id: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.db = db
        self.local_date = local_date
        self.now_fn = now_fn
        self.saved_id = saved_id
        self.item_id = item_id
        self.task: Optional[InspirationTask] = None
        self.setWindowTitle("今天做一件")
        self.resize(520, 320)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(H2("今天做一件"))
        layout.addWidget(Muted(f"日期：{local_date}。只安排到一天，不自动打卡。"))

        layout.addWidget(Tiny("标题"))
        self.title_edit = QLineEdit(title)
        self.title_edit.selectAll()
        layout.addWidget(self.title_edit)

        layout.addWidget(Tiny("挂到（可选，二选一）"))
        self.target = QComboBox()
        self.target.addItem("不挂，只放在今天", ("none", None))
        for habit in list_habits(db):
            self.target.addItem(f"习惯 · {habit.name}", ("habit", habit.id))
        for template in list_templates(db):
            self.target.addItem(f"模板 · {template.name}", ("template", template.id))
        layout.addWidget(self.target)

        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
        self.error.hide()
        layout.addWidget(self.error)

        actions = Row(spacing=8)
        actions.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        self.save_button = PrimaryButton(tooltip("加入今天", "Ctrl+Enter"))
        self.save_button.setToolTip(tooltip("加入今天", "Ctrl+Enter"))
        actions.add(cancel)
        actions.add(self.save_button)
        layout.addWidget(actions)

        self.save_button.clicked.connect(self._submit)
        self._ime_guard = install_line_submit(
            self, self.title_edit, self.save_button, self._submit
        )
        self.title_edit.setFocus()

    def _submit(self) -> None:
        title = self.title_edit.text().strip()
        if not title:
            return
        kind, ref_id = self.target.currentData()
        self.task = create_task(
            self.db,
            title=title,
            local_date=self.local_date,
            now_ms=self.now_fn(),
            habit_id=ref_id if kind == "habit" else None,
            template_id=ref_id if kind == "template" else None,
            saved_id=self.saved_id,
            item_id=self.item_id,
        )
        self.accept()


class InspirationLibraryDialog(QDialog):
    """灵感库抽屉：不新增页面，Esc 关闭。"""

    changed = pyqtSignal()

    def __init__(self, db: Database, local_date: str, now_fn, parent=None):
        super().__init__(parent)
        self.db = db
        self.local_date = local_date
        self.now_fn = now_fn
        self._saved: List[SavedInspiration] = []
        self.setWindowTitle("灵感库")
        self.resize(760, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(10)
        layout.addWidget(H2("灵感库"))
        layout.addWidget(Muted("存下来的内容留在本机；备注与「今天做一件」会随加密同步。"))

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索标题、来源或备注")
        layout.addWidget(self.search)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setStyleSheet(
            f"QListWidget {{ background: {COLORS['surface']}; border: 1px solid {COLORS['line']}; "
            f"border-radius: 10px; }} "
            f"QListWidget::item {{ border-bottom: 1px solid {COLORS['wash']}; padding: 6px; }} "
            f"QListWidget::item:selected {{ background: {COLORS['accent_soft']}; color: {COLORS['ink']}; }}"
        )
        layout.addWidget(self.list, 1)

        self.empty = Muted("")
        layout.addWidget(self.empty)
        self.status = Tiny("")
        layout.addWidget(self.status)

        actions = Row(spacing=8)
        self.open_button = GhostButton(tooltip("打开链接", "Alt+O"))
        self.open_button.setToolTip(tooltip("打开链接", "Alt+O"))
        self.task_button = PrimaryButton(tooltip("今天做一件", "Alt+T"))
        self.task_button.setToolTip(tooltip("今天做一件", "Alt+T"))
        close = GhostButton("关闭")
        actions.add(self.open_button)
        actions.add(self.task_button)
        actions.add(1)
        actions.add(close)
        layout.addWidget(actions)

        self.open_button.clicked.connect(self._open)
        self.task_button.clicked.connect(self._make_task)
        close.clicked.connect(self.accept)
        self.search.textChanged.connect(self._reload)
        self.list.itemDoubleClicked.connect(lambda _item: self._open())

        QShortcut(QKeySequence("Alt+O"), self, activated=self._open)
        QShortcut(QKeySequence("Alt+T"), self, activated=self._make_task)
        self._reload()
        self.search.setFocus()

    def _reload(self) -> None:
        query = self.search.text().strip().lower()
        self._saved = list_saved(self.db)
        if query:
            self._saved = [
                item
                for item in self._saved
                if query in item.title.lower()
                or query in item.source_name.lower()
                or query in (item.note or "").lower()
            ]
        self.list.clear()
        for saved in self._saved:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, saved.id)
            widget = self._row_widget(saved)
            item.setSizeHint(widget.sizeHint())
            self.list.addItem(item)
            self.list.setItemWidget(item, widget)
        if self.list.count():
            self.list.setCurrentRow(0)
            self.list.show()
            self.empty.hide()
        else:
            self.list.hide()
            self.empty.setText(
                "没有匹配的灵感。" if query else "看到想留下的，在今日页点「存为灵感」。"
            )
            self.empty.show()
        enabled = bool(self._saved)
        self.open_button.setEnabled(enabled)
        self.task_button.setEnabled(enabled)

    def _row_widget(self, saved: SavedInspiration) -> QWidget:
        widget = QWidget()
        box = QVBoxLayout(widget)
        box.setContentsMargins(8, 4, 8, 4)
        box.setSpacing(2)
        box.addWidget(H3(saved.title))
        detail = f"{saved.source_name} · {_fmt_date(saved.created_at)}"
        if saved.url:
            detail += f" · {saved.url}"
        box.addWidget(Tiny(detail))
        if saved.note:
            box.addWidget(Muted(saved.note))
        return widget

    def _current(self) -> Optional[SavedInspiration]:
        item = self.list.currentItem()
        if item is None:
            return None
        saved_id = item.data(Qt.UserRole)
        return next((saved for saved in self._saved if saved.id == saved_id), None)

    def _open(self) -> None:
        saved = self._current()
        if saved is None:
            return
        if not saved.url:
            self.status.setText("这条没有链接。")
            return
        QDesktopServices.openUrl(QUrl(saved.url))

    def _make_task(self) -> None:
        saved = self._current()
        if saved is None:
            return
        dialog = InspirationTaskDialog(
            self.db,
            saved.title,
            self.local_date,
            self.now_fn,
            saved_id=saved.id,
            parent=self,
        )
        if dialog.exec_() and dialog.task is not None:
            self.status.setText(f"已加入今天：{dialog.task.title}")
            self.changed.emit()


class SourceSettingsDialog(QDialog):
    """内置源开关与自动刷新间隔；只改本地配置，不在这里发请求。"""

    saved = pyqtSignal()

    def __init__(self, db: Database, now_fn, parent=None):
        super().__init__(parent)
        self.db = db
        self.now_fn = now_fn
        self.setWindowTitle("热点源设置")
        self.resize(560, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(8)
        layout.addWidget(H2("热点源"))
        layout.addWidget(
            Muted("只使用官方 API 或站点 RSS；只发 GET，不带账号与 cookie。失败时静默沿用缓存。")
        )

        self._boxes = []
        for config in list_source_configs(db):
            builtin = source_by_id(config.id)
            label = config.name
            if builtin is not None and builtin.default_enabled:
                label += "（默认开启）"
            box = QCheckBox(label)
            box.setChecked(config.enabled)
            layout.addWidget(box)
            hint = config.description
            if config.last_error:
                hint += f" · 上次失败：{config.last_error}"
            layout.addWidget(Tiny(hint))
            self._boxes.append((config.id, box))

        layout.addWidget(Tiny("自动刷新"))
        self.interval = QComboBox()
        for label, minutes in (
            ("关闭自动刷新", 0),
            ("每 15 分钟", 15),
            ("每 30 分钟", 30),
            ("每 60 分钟", 60),
        ):
            self.interval.addItem(label, minutes)
        current = load_interval(db)
        index = self.interval.findData(current)
        self.interval.setCurrentIndex(index if index >= 0 else 2)
        layout.addWidget(self.interval)
        layout.addWidget(Muted("打开今日页时，缓存超过间隔才在后台刷新；不做常驻定时任务。"))
        layout.addStretch(1)

        actions = Row(spacing=8)
        actions.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("保存")
        save.clicked.connect(self._save)
        actions.add(cancel)
        actions.add(save)
        layout.addWidget(actions)

    def _save(self) -> None:
        now = self.now_fn()
        for source_id, box in self._boxes:
            set_source_enabled(self.db, source_id, box.isChecked(), now)
        save_interval(self.db, int(self.interval.currentData()))
        self.saved.emit()
        self.accept()
