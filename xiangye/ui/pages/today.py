"""今日页：一眼看完今天的状态，不制造压迫感。"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QLabel, QVBoxLayout

from ...core.dates import add_days, local_date_of, local_date_start_ms, week_start_of
from ...core.money import format_cents, format_duration, format_hours
from ...data.repositories.habits import find_checkin, list_habits, list_savings_goals
from ...data.repositories.ledger import list_recent_txns, list_rules, list_txns, savings_total, time_asset_balance
from ...data.repositories.sessions import list_sessions
from ...data.services.entry import checkin_habit
from ..dialogs import NewHabitDialog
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

    def _new_habit(self) -> None:
        habits = list_habits(self.win.db)
        template_id = habits[0].template_id if habits else None
        dialog = NewHabitDialog(self.win.db, template_id, self)
        if dialog.exec_():
            self.win.status("已创建习惯。")
            self.win.refresh_all()
