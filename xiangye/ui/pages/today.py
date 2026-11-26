"""今日页：一眼看完今天的状态，不制造压迫感。"""

import time

from PyQt5.QtCore import QThreadPool, QUrl, Qt
from PyQt5.QtGui import QDesktopServices, QKeySequence
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QShortcut,
    QVBoxLayout,
    QWidget,
)

from ...core.dates import add_days, local_date_of, local_date_start_ms, week_start_of
from ...core.money import format_cents, format_duration, format_hours
from ...data.repositories.habits import find_checkin, list_habits, list_savings_goals
from ...data.repositories.inspiration import (
    cache_fetched_items,
    cache_summary,
    find_saved_by_url,
    list_cached_items,
    list_tasks,
    save_inspiration,
    set_task_state,
)
from ...data.repositories.ledger import list_recent_txns, list_rules, list_txns, savings_total, time_asset_balance
from ...data.repositories.sessions import list_sessions
from ...data.services.entry import checkin_habit
from ...inspiration.sources import (
    enabled_sources,
    ensure_builtin_sources,
    load_interval,
    record_source_result,
)
from ..dialogs import NewHabitDialog
from ..inspiration import (
    InspirationLibraryDialog,
    InspirationTaskDialog,
    ManualPasteDialog,
    SourceSettingsDialog,
)
from ..inspiration_worker import FetchWorker
from ..shortcuts import tooltip
from ..theme import COLORS
from ..widgets import Card, GhostButton, H2, H3, Muted, Page, PrimaryButton, Progress, Row, Stat, Tiny, clear_layout


class TodayPage(Page):
    def __init__(self, window, parent=None):
        super().__init__("今日", "只看今天，不催进度。", parent)
        self.win = window

        self.stats_row = Row(spacing=14)
        self.focus_stat = Stat("今日净专注")
        self.asset_stat = Stat("时间资产余额")
        self.spend_stat = Stat("本周支出")
        for stat in (self.focus_stat, self.asset_stat, self.spend_stat):
            stat.setSizePolicy(stat.sizePolicy().horizontalPolicy(), stat.sizePolicy().verticalPolicy())
            self.stats_row.add(stat, 1)
        self.add(self.stats_row)

        self._insp_expanded = False
        self._items = []
        self._focus_task_id = None
        self._fetch_inflight = False
        self._last_attempt_ms = 0
        self._worker = None

        self.insp_card = Card()
        insp_header = Row()
        insp_header.add(H2("今日灵感"))
        insp_header.add(1)
        self.insp_status = Tiny("")
        insp_header.add(self.insp_status)
        self.insp_sources = GhostButton("源设置")
        self.insp_sources.clicked.connect(self._open_source_settings)
        insp_header.add(self.insp_sources)
        self.insp_paste = GhostButton("手动粘贴")
        self.insp_paste.setToolTip(tooltip("手动粘贴", "Ctrl+Shift+V"))
        self.insp_paste.clicked.connect(self._open_paste)
        insp_header.add(self.insp_paste)
        self.insp_library = GhostButton("灵感库")
        self.insp_library.clicked.connect(self._open_library)
        insp_header.add(self.insp_library)
        self.insp_toggle = GhostButton("展开")
        self.insp_toggle.clicked.connect(self._toggle_inspiration)
        insp_header.add(self.insp_toggle)
        self.insp_card.body.addWidget(insp_header)

        self.insp_empty = Muted("")
        self.insp_card.body.addWidget(self.insp_empty)

        self.insp_list = QListWidget()
        self.insp_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.insp_list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.insp_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.insp_list.setStyleSheet(
            "QListWidget { background: transparent; border: none; } "
            f"QListWidget::item {{ border-bottom: 1px solid {COLORS['wash']}; padding: 2px 4px; }} "
            f"QListWidget::item:selected {{ background: {COLORS['accent_soft']}; border-radius: 8px; }}"
        )
        self.insp_card.body.addWidget(self.insp_list)

        self.insp_tasks_title = Tiny("今天从灵感里挑的事")
        self.insp_card.body.addWidget(self.insp_tasks_title)
        self.insp_tasks_box = QVBoxLayout()
        self.insp_tasks_box.setSpacing(4)
        self.insp_card.body.addLayout(self.insp_tasks_box)
        self.add(self.insp_card)

        ensure_builtin_sources(self.win.db, self.win.now_ms())

        for key, slot in (
            ("Ctrl+R", self._refresh_local),
            ("Ctrl+Shift+V", self._open_paste),
            ("Alt+S", self._save_active),
            ("Alt+T", self._task_active),
            ("Alt+O", self._open_active),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

        checkin_card = Card()
        header = Row()
        header.add(H2("习惯打卡"))
        header.add(1)
        new_habit = GhostButton("新建习惯")
        new_habit.clicked.connect(self._new_habit)
        header.add(new_habit)
        checkin_card.body.addWidget(header)
        self.checkin_box = QVBoxLayout()
        self.checkin_box.setSpacing(8)
        checkin_card.body.addLayout(self.checkin_box)
        self.add(checkin_card)

        bottom = Row(spacing=14)
        txn_card = Card()
        txn_header = Row()
        txn_header.add(H2("最近记账"))
        txn_header.add(1)
        open_quick = GhostButton("记一笔")
        open_quick.setToolTip(tooltip("记一笔", "Ctrl+N"))
        open_quick.clicked.connect(self.win.open_quick_entry)
        txn_header.add(open_quick)
        txn_card.body.addWidget(txn_header)
        self.txn_box = QVBoxLayout()
        self.txn_box.setSpacing(6)
        txn_card.body.addLayout(self.txn_box)
        bottom.add(txn_card, 3)

        savings_card = Card()
        savings_card.body.addWidget(H2("目标储蓄"))
        self.savings_box = QVBoxLayout()
        self.savings_box.setSpacing(10)
        savings_card.body.addLayout(self.savings_box)
        bottom.add(savings_card, 2)
        self.add(bottom)

        self.add_stretch()

    def reload(self) -> None:
        db = self.win.db
        settings = self.win.settings
        now = self.win.now_ms()
        today = local_date_of(now, settings.tz_offset_minutes)
        start = local_date_start_ms(today, settings.tz_offset_minutes)
        end = local_date_start_ms(add_days(today, 1), settings.tz_offset_minutes)

        sessions = list_sessions(db, start, end)
        focused = sum(s.focused_ms or 0 for s in sessions)
        self.focus_stat.set_value(
            format_duration(focused) if focused else "0:00",
            f"{len(sessions)} 段专注 · {today}" if sessions else "今天还没有专注记录",
        )

        balance = time_asset_balance(db)
        self.asset_stat.set_value(format_hours(balance), "按规则累计，可随时导出")

        week_start = week_start_of(today)
        week_end = add_days(week_start, 6)
        week_txns = list_txns(db, week_start, week_end)
        spent = sum(t.amount_cents for t in week_txns if t.type == "expense")
        budget = settings.week_budget_cents
        if budget:
            self.spend_stat.set_value(format_cents(spent), f"本周预算 {format_cents(budget)}")
        else:
            self.spend_stat.set_value(format_cents(spent), "本周累计（未设预算）")

        self._reload_checkins(today)
        self._reload_txns()
        self._reload_savings()
        self._reload_inspiration(today)

    def _reload_checkins(self, today: str) -> None:
        clear_layout(self.checkin_box)
        habits = list_habits(self.win.db)
        if not habits:
            self.checkin_box.addWidget(
                Muted("还没有习惯。点右上角新建，或到设置里启用一个示例模板。")
            )
            return

        for habit in habits:
            row = Row(spacing=10)
            name = QLabel(habit.name)
            name.setStyleSheet("font-size: 13px;")
            row.add(name, 1)

            done = find_checkin(self.win.db, habit.id, today)
            if done and done.status == "done":
                badge = Tiny("已打卡")
                badge.setStyleSheet(f"color: {COLORS['accent']}; font-size: 12px;")
                row.add(badge)
            else:
                button = PrimaryButton("打卡")
                button.setFixedWidth(88)
                button.clicked.connect(lambda _checked, h=habit: self._checkin(h.id, today))
                row.add(button)
            self.checkin_box.addWidget(row)

    def _checkin(self, habit_id: str, today: str) -> None:
        result = checkin_habit(
            self.win.db,
            habit_id=habit_id,
            local_date=today,
            now_ms=self.win.now_ms(),
            rules=list_rules(self.win.db),
            rates=self.win.settings.rates,
        )
        message = "已打卡。" if result.created else "今天已经打过卡了。"
        if result.effects:
            message += f" 自动执行了 {len(result.effects)} 条规则。"
        self.win.status(message)
        self.win.refresh_all()

    def _reload_txns(self) -> None:
        clear_layout(self.txn_box)
        txns = list_recent_txns(self.win.db, 5)
        if not txns:
            self.txn_box.addWidget(Muted("还没有记录。记一笔只要三步。"))
            return
        for txn in txns:
            row = Row(spacing=10)
            if txn.category_name:
                label = txn.category_name
            elif txn.type == "zero":
                label = "零支出"
            elif txn.type == "savings":
                label = "储蓄"
            else:
                label = txn.local_date
            row.add(Tiny(label), 1)
            amount = QLabel(format_cents(txn.amount_cents))
            amount.setAlignment(Qt.AlignRight)
            amount.setStyleSheet("font-size: 13px; font-weight: 600;")
            row.add(amount)
            self.txn_box.addWidget(row)

    def _reload_savings(self) -> None:
        clear_layout(self.savings_box)
        goals = list_savings_goals(self.win.db)
        if not goals:
            self.savings_box.addWidget(Muted("还没有储蓄目标。启用示例模板会带一个。"))
            return
        for goal in goals:
            saved = savings_total(self.win.db, goal.id)
            progress = Progress()
            progress.set_ratio(saved / goal.target_cents if goal.target_cents else 0)
            line = Row()
            line.add(H3(goal.name), 1)
            line.add(Tiny(f"{format_cents(saved)} / {format_cents(goal.target_cents)}"))
            self.savings_box.addWidget(line)
            self.savings_box.addWidget(progress)

    # ---------- 今日灵感（P0 只有手动粘贴） ----------
    def _today(self) -> str:
        return local_date_of(self.win.now_ms(), self.win.settings.tz_offset_minutes)

    def _reload_inspiration(self, today: str) -> None:
        db = self.win.db
        limit = 10 if self._insp_expanded else 3
        self._items = list_cached_items(db, limit)
        summary = cache_summary(db)
        if not self._fetch_inflight:
            if summary:
                stamp = time.strftime("%H:%M", time.localtime(summary["last_at"] / 1000))
                self.insp_status.setText(f"本地缓存 · {stamp} · {summary['count']} 条")
            else:
                self.insp_status.setText("")
        self.insp_toggle.setText("收起" if self._insp_expanded else "展开")
        self.insp_toggle.setVisible(
            bool(summary and (summary["count"] > 3 or self._insp_expanded))
        )

        self.insp_list.clear()
        for index, cached in enumerate(self._items):
            item = QListWidgetItem()
            widget = self._inspiration_row(index, cached)
            item.setSizeHint(widget.sizeHint())
            self.insp_list.addItem(item)
            self.insp_list.setItemWidget(item, widget)
        self.insp_list.setVisible(bool(self._items))
        if self._items:
            self.insp_list.setCurrentRow(0)
            self.insp_list.setFixedHeight(min(len(self._items), 10) * 52 + 4)
        else:
            self.insp_list.setFixedHeight(0)
        self.insp_empty.setVisible(not self._items)
        self.insp_empty.setText("还没有热点。点「源设置」启用内置源，或手动粘贴一条。")
        self._reload_insp_tasks(today)
        self._maybe_auto_refresh(summary)

    def _inspiration_row(self, index: int, cached) -> QWidget:
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(4, 6, 4, 6)
        row.setSpacing(8)
        rank = Tiny(f"{cached.rank:02d}")
        rank.setFixedWidth(26)
        row.addWidget(rank)
        title = QLabel(cached.title)
        title.setStyleSheet("font-size: 13px;")
        title.setToolTip(cached.title)
        title.setMaximumWidth(430)
        row.addWidget(title, 1)
        row.addWidget(Tiny(cached.source_name))

        saved = find_saved_by_url(self.win.db, cached.url) if cached.url else None
        save = GhostButton("已存" if saved else "存为灵感")
        save.setToolTip(tooltip("存为灵感", "Alt+S"))
        save.setEnabled(saved is None)
        save.clicked.connect(lambda _checked, i=index: self._save_item(i))
        row.addWidget(save)

        task = GhostButton("今天做一件")
        task.setToolTip(tooltip("今天做一件", "Alt+T"))
        task.clicked.connect(lambda _checked, i=index: self._make_task(i))
        row.addWidget(task)

        open_button = GhostButton("打开")
        open_button.setToolTip(tooltip("打开链接", "Alt+O"))
        open_button.setEnabled(bool(cached.url))
        open_button.clicked.connect(lambda _checked, i=index: self._open_item(i))
        row.addWidget(open_button)
        return widget

    def _reload_insp_tasks(self, today: str) -> None:
        clear_layout(self.insp_tasks_box)
        tasks = list_tasks(self.win.db, today)
        self.insp_tasks_title.setVisible(bool(tasks) or self._insp_expanded)
        if not tasks:
            if self._insp_expanded:
                self.insp_tasks_box.addWidget(Muted("今天还没有从灵感里挑事情。"))
            return
        for task in tasks[:5]:
            check = QCheckBox(task.title)
            check.setChecked(task.state == "done")
            check.stateChanged.connect(
                lambda state, task_id=task.id: self._set_task_state(task_id, state)
            )
            self.insp_tasks_box.addWidget(check)
            if task.id == self._focus_task_id:
                check.setFocus()
                self._focus_task_id = None

    def _set_task_state(self, task_id: str, state: int) -> None:
        set_task_state(
            self.win.db, task_id, "done" if state else "pending", self.win.now_ms()
        )
        self.win.status("已标记完成。" if state else "已恢复为待办。")

    def _active_index(self) -> int:
        row = self.insp_list.currentRow()
        if 0 <= row < len(self._items):
            return row
        return 0 if self._items else -1

    def _save_item(self, index: int) -> None:
        if not (0 <= index < len(self._items)):
            return
        cached = self._items[index]
        self.insp_list.setCurrentRow(index)
        _saved, created = save_inspiration(
            self.win.db,
            cached.title,
            cached.url,
            cached.source_name,
            self.win.now_ms(),
            item_id=cached.id,
        )
        self.win.status("已存入灵感库。" if created else "这条已经在灵感库里。")
        self._reload_inspiration(self._today())
        self.insp_list.setCurrentRow(min(index, max(0, len(self._items) - 1)))

    def _make_task(self, index: int) -> None:
        if not (0 <= index < len(self._items)):
            return
        cached = self._items[index]
        self.insp_list.setCurrentRow(index)
        dialog = InspirationTaskDialog(
            self.win.db,
            cached.title,
            self._today(),
            self.win.now_ms,
            item_id=cached.id,
            parent=self,
        )
        if dialog.exec_() and dialog.task is not None:
            self._focus_task_id = dialog.task.id
            self.win.status(f"已加入今天：{dialog.task.title}")
            self._reload_inspiration(self._today())

    def _open_item(self, index: int) -> None:
        if not (0 <= index < len(self._items)):
            return
        cached = self._items[index]
        self.insp_list.setCurrentRow(index)
        if not cached.url:
            self.win.status("这条没有链接。")
            return
        QDesktopServices.openUrl(QUrl(cached.url))

    def _save_active(self) -> None:
        index = self._active_index()
        if index >= 0:
            self._save_item(index)

    def _task_active(self) -> None:
        index = self._active_index()
        if index >= 0:
            self._make_task(index)

    def _open_active(self) -> None:
        index = self._active_index()
        if index >= 0:
            self._open_item(index)

    def _refresh_local(self) -> None:
        if self._fetch_inflight:
            return
        self._last_attempt_ms = 0
        self._start_fetch()

    def _maybe_auto_refresh(self, summary) -> None:
        if self._fetch_inflight or not self.isVisible():
            return
        minutes = load_interval(self.win.db)
        if minutes <= 0:
            return
        now = self.win.now_ms()
        if summary and now - summary["last_at"] < minutes * 60_000:
            return
        if now - self._last_attempt_ms < 5 * 60_000:
            return
        self._start_fetch()

    def _start_fetch(self) -> None:
        sources = enabled_sources(self.win.db)
        if not sources:
            self.insp_status.setText("未启用热点源")
            return
        self._fetch_inflight = True
        self._last_attempt_ms = self.win.now_ms()
        self.insp_status.setText("正在获取…")
        worker = FetchWorker(sources)
        worker.signals.done.connect(self._on_fetch_done)
        worker.signals.failed.connect(self._on_fetch_failed)
        self._worker = worker
        QThreadPool.globalInstance().start(worker)

    def _on_fetch_done(self, report) -> None:
        self._fetch_inflight = False
        now = self.win.now_ms()
        for source_id, code in report.errors:
            record_source_result(self.win.db, source_id, code, now)
        for result in report.results:
            if not result.error_code:
                record_source_result(self.win.db, result.source_id, None, now)

        if report.items:
            written = cache_fetched_items(self.win.db, report.items, now)
            self._reload_inspiration(self._today())
            self.insp_status.setText(
                f"已更新 · {time.strftime('%H:%M')} · {written} 条"
            )
            return

        self._reload_inspiration(self._today())
        summary = cache_summary(self.win.db)
        if summary:
            stamp = time.strftime("%H:%M", time.localtime(summary["last_at"] / 1000))
            self.insp_status.setText(f"离线 · 显示 {stamp} 缓存")
        elif report.errors:
            self.insp_status.setText("暂时取不到热点")
        else:
            self.insp_status.setText("暂时没有新内容")

    def _on_fetch_failed(self, _code: str) -> None:
        self._fetch_inflight = False
        self._reload_inspiration(self._today())
        summary = cache_summary(self.win.db)
        if summary:
            stamp = time.strftime("%H:%M", time.localtime(summary["last_at"] / 1000))
            self.insp_status.setText(f"离线 · 显示 {stamp} 缓存")
        else:
            self.insp_status.setText("暂时取不到热点")

    def _open_source_settings(self) -> None:
        dialog = SourceSettingsDialog(self.win.db, self.win.now_ms, self)
        dialog.saved.connect(self._on_sources_saved)
        dialog.exec_()

    def _on_sources_saved(self) -> None:
        self._last_attempt_ms = 0
        self._reload_inspiration(self._today())

    def _toggle_inspiration(self) -> None:
        self._insp_expanded = not self._insp_expanded
        self._reload_inspiration(self._today())

    def _open_paste(self) -> None:
        dialog = ManualPasteDialog(self.win.db, self.win.now_ms, self)
        if dialog.exec_() and dialog.written:
            self.win.status(f"已加入 {dialog.written} 条热点。")
            self._reload_inspiration(self._today())

    def _open_library(self) -> None:
        dialog = InspirationLibraryDialog(
            self.win.db, self._today(), self.win.now_ms, self
        )
        dialog.changed.connect(lambda: self._reload_inspiration(self._today()))
        dialog.exec_()
        self._reload_inspiration(self._today())

    def _new_habit(self) -> None:
        habits = list_habits(self.win.db)
        template_id = habits[0].template_id if habits else None
        dialog = NewHabitDialog(self.win.db, template_id, self)
        if dialog.exec_():
            self.win.status("已创建习惯。")
            self.win.refresh_all()
