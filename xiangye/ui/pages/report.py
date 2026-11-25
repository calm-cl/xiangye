"""周报页：图表只在这里出现；叙事是规则化文案，不接 LLM。"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QLabel, QVBoxLayout

from ...core.dates import add_days, local_date_of, week_start_of
from ...core.money import format_cents, format_hours
from ...data.services.report import load_weekly_report
from ..theme import COLORS
from ..widgets import BarChart, Card, GhostButton, H2, H3, Muted, Page, Row, Stat, Tiny, clear_layout


class ReportPage(Page):
    def __init__(self, window, parent=None):
        super().__init__("周报", "只看趋势，不做评判。", parent)
        self.win = window
        self.week_start = None

        toolbar = Row(spacing=8)
        self.range_label = H2("")
        toolbar.add(self.range_label)
        toolbar.add(1)
        prev = GhostButton("上一周")
        prev.clicked.connect(lambda: self._shift(-7))
        this_week = GhostButton("本周")
        this_week.clicked.connect(self._go_this_week)
        nxt = GhostButton("下一周")
        nxt.clicked.connect(lambda: self._shift(7))
        toolbar.add(prev)
        toolbar.add(this_week)
        toolbar.add(nxt)
        self.add(toolbar)

        stats = Row(spacing=14)
        self.focus_stat = Stat("净专注")
        self.checkin_stat = Stat("打卡率")
        self.spend_stat = Stat("支出")
        self.savings_stat = Stat("自动储蓄")
        for stat in (self.focus_stat, self.checkin_stat, self.spend_stat, self.savings_stat):
            stats.add(stat, 1)
        self.add(stats)

        chart_card = Card()
        chart_card.body.addWidget(H3("每天净专注"))
        self.chart = BarChart()
        chart_card.body.addWidget(self.chart)
        self.add(chart_card)

        narrative_card = Card()
        narrative_card.body.addWidget(H2("这一周"))
        self.narrative_box = QVBoxLayout()
        self.narrative_box.setSpacing(6)
        narrative_card.body.addLayout(self.narrative_box)
        self.add(narrative_card)

        suggest_card = Card(variant="cardAccent")
        suggest_card.body.addWidget(H2("可以试试"))
        self.suggest_box = QVBoxLayout()
        self.suggest_box.setSpacing(6)
        suggest_card.body.addLayout(self.suggest_box)
        self.add(suggest_card)

        category_card = Card()
        category_card.body.addWidget(H2("支出结构"))
        self.category_box = QVBoxLayout()
        self.category_box.setSpacing(6)
        category_card.body.addLayout(self.category_box)
        self.add(category_card)

        self.add_stretch()

    def _go_this_week(self) -> None:
        today = local_date_of(self.win.now_ms(), self.win.settings.tz_offset_minutes)
        self.week_start = week_start_of(today)
        self.reload()

    def _shift(self, days: int) -> None:
        if not self.week_start:
            self._go_this_week()
            return
        self.week_start = add_days(self.week_start, days)
        self.reload()

    def reload(self) -> None:
        if not self.week_start:
            today = local_date_of(self.win.now_ms(), self.win.settings.tz_offset_minutes)
            self.week_start = week_start_of(today)

        report = load_weekly_report(
            self.win.db,
            self.week_start,
            self.win.settings.tz_offset_minutes,
            self.win.settings.week_budget_cents,
        )
        metrics = report.metrics
        end = add_days(self.week_start, 6)
        self.range_label.setText(f"{self.week_start} — {end}")

        self.focus_stat.set_value(
            format_hours(metrics.focused_ms),
            f"峰值在周{'一二三四五六日'[metrics.peak_day_index]}",
        )
        self.checkin_stat.set_value(
            f"{round(metrics.checkin_rate * 100)}%",
            f"{metrics.checkin_done} / {metrics.checkin_expected or 0} 次",
        )
        self.spend_stat.set_value(
            format_cents(metrics.spend_cents),
            f"冲动 {metrics.impulse_count} 次" if metrics.impulse_count else "本周无冲动标记",
        )
        self.savings_stat.set_value(format_cents(metrics.savings_cents), "来自专注规则")

        self.chart.set_values(metrics.daily_focused_ms)

        clear_layout(self.narrative_box)
        for line in report.narrative:
            self.narrative_box.addWidget(Muted(line))

        clear_layout(self.suggest_box)
        for line in report.suggestions:
            self.suggest_box.addWidget(Muted(f"· {line}"))

        clear_layout(self.category_box)
        if not metrics.categories:
            self.category_box.addWidget(Muted("本周还没有支出记录。"))
            return
        for slice_ in metrics.categories:
            row = Row()
            row.add(Tiny(slice_["category_name"]), 1)
            share = QLabel(f"{round(slice_['share'] * 100)}%")
            share.setStyleSheet(f"color: {COLORS['ink_tertiary']}; font-size: 11px;")
            row.add(share)
            amount = QLabel(format_cents(slice_["cents"]))
            amount.setAlignment(Qt.AlignRight)
            amount.setStyleSheet("font-size: 12px;")
            row.add(amount)
            self.category_box.addWidget(row)
