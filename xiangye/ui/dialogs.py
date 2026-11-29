"""对话框：快速记账、结算、新建习惯/模板、新建规则。"""

from typing import List, Optional

from PyQt5.QtCore import QDateTime, QRegExp, Qt, QTimer
from PyQt5.QtGui import QRegExpValidator
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.amount_entry import apply_yuan_delta, recent_amount_cents
from ..core.categories import QUICK_YUAN, TOP_CATEGORIES, sort_leaves, top_category
from ..core.config.rates import RatesConfig
from ..core.impulse_pairs import (
    SIDE_CLEAR,
    SIDE_IMPULSE,
    pick_pairs,
    validate_choice,
)
from ..core.money import cents_to_yuan, format_cents, format_duration, parse_yuan_to_cents
from ..core.rules.engine import plan_rule_effects
from ..core.timer.focus_machine import apply_focus_event
from ..core.timer.settle import plan_settlement
from ..core.types import FocusSessionRecord
from ..data.db import Database
from ..data.repositories.habits import create_habit, create_template, list_savings_goals
from ..data.repositories.ledger import create_rule
from ..data.repositories.sessions import save_session
from ..data.services.category_usage import load_category_usage, record_category_usage
from ..data.services.entry import quick_entry
from ..data.services.settle import settle_focus_session
from .theme import COLORS
from .widgets import Card, Chip, GhostButton, H2, H3, Muted, PrimaryButton, Row, Tiny, clear_layout

TAGS = [("tag-focus", "专注"), ("tag-flow", "心流"), ("tag-tired", "疲惫"), ("tag-anxious", "焦虑")]


def describe_action(action: dict) -> str:
    kind = action.get("kind")
    if kind == "timeAsset.deposit":
        return f"时间资产 +{action['delta_ms'] // 60_000} 分钟"
    if kind == "savings.deposit":
        return f"目标储蓄 +{format_cents(action['amount_cents'])}"
    if kind == "txn.create":
        return f"记一笔 {format_cents(action['amount_cents'])}"
    if kind == "reminder.create":
        return f"收件箱提醒：{action['title']}"
    return "未知动作"


class QuickEntryDialog(QDialog):
    """金额速选/微调 + 两级分类；回车保存，不做二次确认。"""

    def __init__(self, db: Database, tz_offset_minutes: int, parent=None):
        super().__init__(parent)
        self.db = db
        self.tz = tz_offset_minutes
        self.txn = None
        self.setWindowTitle("记一笔")
        self.setFixedWidth(470)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)

        layout.addWidget(H2("记一笔"))
        layout.addWidget(Muted("点金额速选或微调，也可以直接输入；分类先点大类再点子类。"))

        self.amount = QLineEdit()
        self.amount.setValidator(QRegExpValidator(QRegExp(r"\d{0,6}(\.\d{0,2})?"), self.amount))
        self.amount.setPlaceholderText("0.00")
        self.amount.setAlignment(Qt.AlignRight)
        self.amount.setStyleSheet("font-size: 32px; padding: 10px; border-radius: 10px;")
        self.amount.returnPressed.connect(self._save)
        layout.addWidget(self.amount)

        quick_row = Row(spacing=6)
        for value in QUICK_YUAN:
            button = GhostButton(f"¥{value}")
            button.clicked.connect(lambda _checked=False, v=value: self._set_amount(str(v)))
            quick_row.add(button)
        quick_row.add(1)
        layout.addWidget(quick_row)

        self._recent = self._load_recent_amounts()
        if self._recent:
            recent_row = Row(spacing=6)
            recent_row.add(Tiny("最近"))
            for cents in self._recent:
                button = GhostButton(format_cents(cents))
                button.clicked.connect(
                    lambda _checked=False, c=cents: self._set_amount(cents_to_yuan(c))
                )
                recent_row.add(button)
            recent_row.add(1)
            layout.addWidget(recent_row)

        self._hold_delta = 0
        self._hold_delay = QTimer(self)
        self._hold_delay.setSingleShot(True)
        self._hold_delay.setInterval(380)
        self._hold_delay.timeout.connect(self._start_repeat)
        self._repeat_timer = QTimer(self)
        self._repeat_timer.setInterval(90)
        self._repeat_timer.timeout.connect(lambda: self._apply_delta(self._hold_delta))

        adjust_row = Row(spacing=6)
        adjust_row.add(Tiny("微调"))
        for label, delta in (("−1", -1), ("+1", 1), ("+10", 10)):
            button = GhostButton(label)
            button.setToolTip("按住可连续增减，金额不会为负")
            button.pressed.connect(lambda d=delta: self._start_adjust(d))
            button.released.connect(self._stop_adjust)
            adjust_row.add(button)
        adjust_row.add(1)
        layout.addWidget(adjust_row)

        layout.addWidget(Tiny("分类（可留空；子类按最近使用与频次排序）"))
        self._usage = load_category_usage(self.db)
        self._top_id = TOP_CATEGORIES[0][0]
        self._category_id: Optional[str] = None
        self._category_name: Optional[str] = None
        top_row = Row(spacing=6)
        self._top_chips: List[Chip] = []
        for top_id, name in TOP_CATEGORIES:
            chip = Chip(name, checked=top_id == self._top_id)
            chip.setProperty("top_id", top_id)
            chip.clicked.connect(lambda _checked, t=top_id: self._select_top(t))
            self._top_chips.append(chip)
            top_row.add(chip)
        top_row.add(1)
        layout.addWidget(top_row)

        self._leaf_row = Row(spacing=6)
        layout.addWidget(self._leaf_row)
        self._render_leaves()

        self._pair_offset = 0
        self._pairs = pick_pairs(self._pair_offset, 2)
        self._impulse_side: Optional[str] = None
        self._impulse_text: Optional[str] = None

        tag_header = Row(spacing=8)
        tag_header.add(Tiny("这一笔…（可选，两侧可都不选）"))
        tag_header.add(1)
        refresh_tags = GhostButton("换一组")
        refresh_tags.setToolTip("换一组成对文案，不会清掉已选金额")
        refresh_tags.clicked.connect(self._refresh_pairs)
        tag_header.add(refresh_tags)
        layout.addWidget(tag_header)

        self.pairs_box = QVBoxLayout()
        self.pairs_box.setSpacing(6)
        layout.addLayout(self.pairs_box)
        self._render_pairs()

        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
        layout.addWidget(self.error)

        buttons = Row()
        buttons.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("保存")
        save.clicked.connect(self._save)
        buttons.add(cancel)
        buttons.add(save)
        layout.addWidget(buttons)

        self.amount.setFocus()

    # ---------- 金额 ----------
    def _set_amount(self, text: str) -> None:
        self.amount.setText(text)
        self.amount.setFocus()

    def _apply_delta(self, delta: int) -> None:
        self.amount.setText(apply_yuan_delta(self.amount.text(), delta))

    def _start_adjust(self, delta: int) -> None:
        self._stop_adjust()
        self._hold_delta = delta
        self._apply_delta(delta)
        self._hold_delay.start()

    def _start_repeat(self) -> None:
        self._repeat_timer.start()

    def _stop_adjust(self) -> None:
        self._hold_delay.stop()
        self._repeat_timer.stop()

    def done(self, result: int) -> None:
        self._stop_adjust()
        super().done(result)

    def _load_recent_amounts(self) -> List[int]:
        if self.db.cipher is None:
            return []
        rows = self.db.all(
            "SELECT amount_cents FROM txn WHERE deleted_at IS NULL AND type = 'expense' "
            "ORDER BY occurred_at DESC LIMIT 50"
        )
        values = []
        for row in rows:
            value = self.db.cipher.decrypt_int("txn", "amount_cents", row["amount_cents"])
            if value is not None:
                values.append(value)
        return recent_amount_cents(values, [v * 100 for v in QUICK_YUAN], 3)

    # ---------- 分类 ----------
    def _select_top(self, top_id: str) -> None:
        self._top_id = top_id
        for chip in self._top_chips:
            chip.setChecked(chip.property("top_id") == top_id)
        if self._category_id:
            mapped = top_category(self._category_id)
            if not mapped or mapped[0] != top_id:
                self._category_id = None
                self._category_name = None
        self._render_leaves()

    def _render_leaves(self) -> None:
        clear_layout(self._leaf_row.layout_)
        self._leaf_chips: List[Chip] = []
        for leaf_id, name in sort_leaves(self._top_id, self._usage):
            chip = Chip(name, checked=self._category_id == leaf_id)
            chip.setProperty("category_id", leaf_id)
            chip.setProperty("category_name", name)
            count = int((self._usage.get(leaf_id) or {}).get("count") or 0)
            chip.setToolTip(f"用过 {count} 次" if count else "还没用过")
            chip.clicked.connect(lambda _checked, c=chip: self._select_leaf(c))
            self._leaf_chips.append(chip)
            self._leaf_row.add(chip)

    def _select_leaf(self, chip: Chip) -> None:
        for other in self._leaf_chips:
            other.setChecked(other is chip)
        if chip.isChecked():
            self._category_id = chip.property("category_id")
            self._category_name = chip.property("category_name")
        else:
            self._category_id = None
            self._category_name = None

    def _render_pairs(self) -> None:
        clear_layout(self.pairs_box)
        self._tag_chips: List[Chip] = []
        for side, title, column in (
            (SIDE_IMPULSE, "偏向冲动", 0),
            (SIDE_CLEAR, "偏向明智 / 必要", 1),
        ):
            row = Row(spacing=6)
            label = Tiny(title)
            label.setMinimumWidth(92)
            row.add(label)
            for pair in self._pairs:
                text = pair[column]
                chip = Chip(text)
                chip.setProperty("side", side)
                chip.setProperty("text", text)
                chip.setChecked(
                    self._impulse_side == side and self._impulse_text == text
                )
                chip.clicked.connect(lambda _checked, c=chip: self._select_impulse(c))
                self._tag_chips.append(chip)
                row.add(chip)
            row.add(1)
            self.pairs_box.addWidget(row)

    def _select_impulse(self, chip: Chip) -> None:
        side = chip.property("side")
        text = chip.property("text")
        if chip.isChecked() and self._impulse_side == side and self._impulse_text == text:
            chip.setChecked(False)
            self._impulse_side = None
            self._impulse_text = None
            return
        for other in getattr(self, "_tag_chips", []):
            other.setChecked(other is chip)
        if chip.isChecked():
            self._impulse_side = side
            self._impulse_text = text
        else:
            self._impulse_side = None
            self._impulse_text = None

    def _refresh_pairs(self) -> None:
        self._pair_offset += len(self._pairs)
        self._pairs = pick_pairs(self._pair_offset, 2)
        self._impulse_side = None
        self._impulse_text = None
        self._render_pairs()

    def _save(self) -> None:
        cents = parse_yuan_to_cents(self.amount.text())
        if cents is None:
            self.error.setText("金额格式不对，最多两位小数，例如 18.50。")
            return
        side = self._impulse_side
        text = self._impulse_text
        if side and not validate_choice(side, text, self._pairs):
            side, text = None, None
        category_id = self._category_id
        category_name = self._category_name
        now_ms = QDateTime.currentMSecsSinceEpoch()
        result = quick_entry(
            self.db,
            amount_cents=cents,
            now_ms=now_ms,
            tz_offset_minutes=self.tz,
            category_id=category_id,
            category_name=category_name,
            is_impulse=side == SIDE_IMPULSE,
            impulse_side=side,
            impulse_text=text,
        )
        if category_id:
            record_category_usage(self.db, category_id, now_ms)
        self.txn = result.txn
        self.accept()


class SettleDialog(QDialog):
    def __init__(
        self,
        db: Database,
        session: FocusSessionRecord,
        rates: RatesConfig,
        tz_offset_minutes: int,
        rules,
        parent=None,
    ):
        super().__init__(parent)
        self.db = db
        self.session = session
        self.rates = rates
        self.tz = tz_offset_minutes
        self.rules = rules
        self.saved = False
        self.discarded = False
        self.result = None
        self.setWindowTitle("结束专注")
        self.setFixedWidth(560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)

        layout.addWidget(H2("这次专注"))
        self.duration = QLabel("")
        self.duration.setObjectName("timerSmall")
        layout.addWidget(self.duration)
        self.summary = Muted("")
        layout.addWidget(self.summary)

        end_form = QFormLayout()
        self.end_edit = QDateTimeEdit()
        self.end_edit.setCalendarPopup(True)
        self.end_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        default_end = session.end_ms or QDateTime.currentMSecsSinceEpoch()
        self.end_edit.setDateTime(QDateTime.fromMSecsSinceEpoch(int(default_end)))
        self.end_edit.dateTimeChanged.connect(self._recalc)
        end_form.addRow(Tiny("结束时间"), self.end_edit)
        layout.addLayout(end_form)

        layout.addWidget(Tiny("标签（可留空）"))
        tag_row = Row(spacing=6)
        self.tag_chips: List[Chip] = []
        for tag_id, name in TAGS:
            chip = Chip(name, checked=tag_id in session.tag_ids)
            chip.setProperty("tag_id", tag_id)
            self.tag_chips.append(chip)
            tag_row.add(chip)
        tag_row.add(1)
        layout.addWidget(tag_row)

        self.preview_card = Card(variant="cardAccent")
        self.preview_card.body.addWidget(Tiny("将自动记录（保存前可预览）"))
        self.preview_box = QVBoxLayout()
        self.preview_card.body.addLayout(self.preview_box)
        layout.addWidget(self.preview_card)

        self.notice = Muted("")
        layout.addWidget(self.notice)

        buttons = Row()
        discard = GhostButton("丢弃本次")
        discard.clicked.connect(self._discard)
        buttons.add(discard)
        buttons.add(1)
        cancel = GhostButton("稍后再说")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("保存结算")
        save.clicked.connect(self._save)
        buttons.add(cancel)
        buttons.add(save)
        layout.addWidget(buttons)

        self._recalc()

    def _planned(self):
        end_ms = int(self.end_edit.dateTime().toMSecsSinceEpoch())
        return plan_settlement(self.session, end_ms)

    def _recalc(self) -> None:
        plan = self._planned()
        self.duration.setText(format_duration(plan.focused_ms))
        paused = sum(
            max(0, (iv.end_ms if iv.end_ms is not None else plan.end_ms) - iv.start_ms)
            for iv in self.session.paused_intervals
        )
        self.summary.setText(
            f"净专注（已扣暂停 {paused // 60_000} 分钟）· 保存后可撤销自动记账"
        )
        self.notice.setText(
            "检测到时钟异常或记录中断，已按保守值计算。" if plan.clock_anomaly else ""
        )
        while self.preview_box.count():
            item = self.preview_box.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        effects = plan_rule_effects(
            self.rules,
            {
                "id": self.session.id,
                "type": "focus.committed",
                "at_ms": plan.end_ms,
                "template_id": self.session.template_id,
                "habit_id": self.session.habit_id,
                "focused_ms": plan.focused_ms,
            },
            self.rates,
        ).effects
        if not effects:
            self.preview_box.addWidget(Muted("没有启用中的规则，这次只记录专注本身。"))
        for effect in effects:
            row = Row()
            row.add(Muted(describe_action(effect.action)))
            row.add(1)
            row.add(Tiny(effect.run_id))
            self.preview_box.addWidget(row)

    def _save(self) -> None:
        plan = self._planned()
        self.result = settle_focus_session(
            self.db,
            session_id=self.session.id,
            end_ms=plan.end_ms,
            now_ms=QDateTime.currentMSecsSinceEpoch(),
            tz_offset_minutes=self.tz,
            rules=self.rules,
            rates=self.rates,
            tag_ids=[c.property("tag_id") for c in self.tag_chips if c.isChecked()],
        )
        self.saved = True
        self.accept()

    def _discard(self) -> None:
        save_session(
            self.db,
            apply_focus_event(self.session, {"type": "DISCARD", "at_ms": QDateTime.currentMSecsSinceEpoch()}),
        )
        self.discarded = True
        self.accept()


class NewHabitDialog(QDialog):
    def __init__(self, db: Database, template_id: Optional[str], parent=None):
        super().__init__(parent)
        self.db = db
        self.template_id = template_id
        self.created = None
        self.setWindowTitle("新建习惯")
        self.setFixedWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(H2("新建习惯"))

        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("例如：背单词 40 个")
        form.addRow(Tiny("名称"), self.name)
        self.cadence = QComboBox()
        self.cadence.addItem("每天", "daily")
        self.cadence.addItem("每周", "weekly")
        form.addRow(Tiny("节奏"), self.cadence)
        self.target = QSpinBox()
        self.target.setRange(1, 7)
        self.target.setValue(7)
        form.addRow(Tiny("每周目标次数"), self.target)
        layout.addLayout(form)

        buttons = Row()
        buttons.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("创建")
        save.clicked.connect(self._save)
        buttons.add(cancel)
        buttons.add(save)
        layout.addWidget(buttons)

    def _save(self) -> None:
        if not self.name.text().strip():
            self.name.setFocus()
            return
        self.created = create_habit(
            self.db,
            name=self.name.text().strip(),
            now_ms=QDateTime.currentMSecsSinceEpoch(),
            template_id=self.template_id,
            cadence=self.cadence.currentData(),
            target_per_week=self.target.value(),
        )
        self.accept()


class NewTemplateDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.created = None
        self.created_habits = []
        self.setWindowTitle("新建场景模板")
        self.setFixedWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(H2("新建场景模板"))
        layout.addWidget(Muted("模板把习惯、专注预设与预算打包在一起，之后可随时改。"))

        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("例如：备考冲刺")
        form.addRow(Tiny("名称"), self.name)
        self.focus_minutes = QSpinBox()
        self.focus_minutes.setRange(5, 180)
        self.focus_minutes.setValue(45)
        self.focus_minutes.setSuffix(" 分钟")
        form.addRow(Tiny("专注预设"), self.focus_minutes)
        self.budget = QSpinBox()
        self.budget.setRange(0, 1_000_000)
        self.budget.setValue(600)
        self.budget.setSuffix(" 元 / 周")
        form.addRow(Tiny("周预算"), self.budget)
        self.habits = QLineEdit()
        self.habits.setPlaceholderText("习惯名称，用逗号分隔（可留空）")
        form.addRow(Tiny("附带习惯"), self.habits)
        layout.addLayout(form)

        buttons = Row()
        buttons.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("创建")
        save.clicked.connect(self._save)
        buttons.add(cancel)
        buttons.add(save)
        layout.addWidget(buttons)

    def _save(self) -> None:
        if not self.name.text().strip():
            self.name.setFocus()
            return
        now = QDateTime.currentMSecsSinceEpoch()
        self.created = create_template(
            self.db,
            name=self.name.text().strip(),
            now_ms=now,
            focus_preset_ms=self.focus_minutes.value() * 60_000,
            budget_limit_cents=self.budget.value() * 100,
        )
        names = [part.strip() for part in self.habits.text().replace("，", ",").split(",")]
        self.created_habits = [
            create_habit(self.db, name=name, now_ms=now, template_id=self.created.id)
            for name in names
            if name
        ]
        self.accept()


class RuleDialog(QDialog):
    def __init__(self, db: Database, parent=None):
        super().__init__(parent)
        self.db = db
        self.created = None
        self.setWindowTitle("新建规则")
        self.setFixedWidth(500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(H2("新建规则"))
        layout.addWidget(Muted("一条规则只做一件事：单一触发 → 单一动作。可随时关闭。"))

        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("例如：专注结束自动存 5 元")
        form.addRow(Tiny("名称"), self.name)

        self.trigger = QComboBox()
        self.trigger.addItem("专注结束", "focus.committed")
        self.trigger.addItem("完成打卡", "checkin.done")
        self.trigger.addItem("记了一笔", "txn.created")
        form.addRow(Tiny("触发"), self.trigger)

        self.action = QComboBox()
        self.action.addItem("存入时间资产", "timeAsset.deposit")
        self.action.addItem("存入目标储蓄", "savings.deposit")
        self.action.addItem("记一笔支出", "txn.create")
        self.action.addItem("创建收件箱提醒", "reminder.create")
        self.action.currentIndexChanged.connect(self._sync_fields)
        form.addRow(Tiny("动作"), self.action)

        self.goal = QComboBox()
        for goal in list_savings_goals(db):
            self.goal.addItem(f"{goal.name}（目标 {format_cents(goal.target_cents)}）", goal.id)
        form.addRow(Tiny("储蓄目标"), self.goal)

        self.amount = QDoubleSpinBox()
        self.amount.setRange(0, 100_000)
        self.amount.setDecimals(2)
        self.amount.setPrefix("¥ ")
        form.addRow(Tiny("金额"), self.amount)

        self.cents_per_hour = QSpinBox()
        self.cents_per_hour.setRange(0, 100_000)
        self.cents_per_hour.setValue(500)
        self.cents_per_hour.setSuffix(" 分 / 小时")
        form.addRow(Tiny("存钱比率"), self.cents_per_hour)

        self.ratio = QDoubleSpinBox()
        self.ratio.setRange(0, 5)
        self.ratio.setDecimals(1)
        self.ratio.setSingleStep(0.5)
        self.ratio.setValue(1.0)
        self.ratio.setSuffix(" 倍")
        form.addRow(Tiny("时间资产比率"), self.ratio)

        self.reminder_title = QLineEdit()
        self.reminder_title.setPlaceholderText("提醒标题")
        form.addRow(Tiny("提醒标题"), self.reminder_title)
        self.reminder_body = QLineEdit()
        self.reminder_body.setPlaceholderText("提醒正文")
        form.addRow(Tiny("提醒正文"), self.reminder_body)

        self.rows = {
            "goal": form.rowCount() - 6,
            "amount": form.rowCount() - 5,
            "cents_per_hour": form.rowCount() - 4,
            "ratio": form.rowCount() - 3,
            "reminder_title": form.rowCount() - 2,
            "reminder_body": form.rowCount() - 1,
        }
        layout.addLayout(form)
        self.form = form

        self.error = QLabel("")
        self.error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
        layout.addWidget(self.error)

        buttons = Row()
        buttons.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("创建规则")
        save.clicked.connect(self._save)
        buttons.add(cancel)
        buttons.add(save)
        layout.addWidget(buttons)

        self._sync_fields()

    def _sync_fields(self) -> None:
        action = self.action.currentData()
        self._set_row_visible(self.rows["goal"], action == "savings.deposit")
        self._set_row_visible(self.rows["cents_per_hour"], action == "savings.deposit")
        self._set_row_visible(self.rows["amount"], action == "txn.create")
        self._set_row_visible(self.rows["ratio"], action == "timeAsset.deposit")
        self._set_row_visible(self.rows["reminder_title"], action == "reminder.create")
        self._set_row_visible(self.rows["reminder_body"], action == "reminder.create")

    def _set_row_visible(self, row: int, visible: bool) -> None:
        label = self.form.itemAt(row, QFormLayout.LabelRole)
        field = self.form.itemAt(row, QFormLayout.FieldRole)
        for item in (label, field):
            if item and item.widget():
                item.widget().setVisible(visible)

    def _save(self) -> None:
        if not self.name.text().strip():
            self.name.setFocus()
            return
        action_type = self.action.currentData()
        trigger_type = self.trigger.currentData()
        if trigger_type == "txn.created" and action_type == "txn.create":
            self.error.setText("不允许「记账触发记账」，会自我放大。")
            return

        payload = {}
        if action_type == "savings.deposit":
            if self.goal.count() == 0:
                self.error.setText("先创建一个储蓄目标。")
                return
            payload = {
                "goalId": self.goal.currentData(),
                "centsPerHour": self.cents_per_hour.value(),
            }
        elif action_type == "txn.create":
            payload = {"amountCents": int(round(self.amount.value() * 100))}
        elif action_type == "timeAsset.deposit":
            payload = {"ratio": self.ratio.value()}
        elif action_type == "reminder.create":
            if not self.reminder_title.text().strip() or not self.reminder_body.text().strip():
                self.error.setText("提醒需要标题和正文。")
                return
            payload = {
                "title": self.reminder_title.text().strip(),
                "body": self.reminder_body.text().strip(),
                "reminderKind": "milestone",
                "severity": "normal",
            }

        self.created = create_rule(
            self.db,
            name=self.name.text().strip(),
            trigger_type=trigger_type,
            trigger_ref_id=None,
            action_type=action_type,
            action_payload=payload,
            now_ms=QDateTime.currentMSecsSinceEpoch(),
        )
        self.accept()
