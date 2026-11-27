"""专注页：开始 / 暂停 / 继续 / 结束结算。

计时只有一份真源（时间戳），界面每秒只是重算；窗口重新激活时再次重算。
"""

import time
from typing import Optional

from PyQt5.QtCore import QDateTime, QTimer
from PyQt5.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QSpinBox, QVBoxLayout

from ...core.focus_suggestions import build_suggestions
from ...core.money import format_duration
from ...core.rules.engine import plan_rule_effects
from ...core.timer.compute_focused_ms import compute_paused_ms
from ...core.timer.dual_clock import evaluate_dual_clock
from ...core.timer.focus_machine import apply_focus_event, create_session
from ...core.types import FocusSessionRecord
from ...data.ids import new_id
from ...data.repositories.habits import list_habits
from ...data.repositories.ledger import list_rules
from ...data.repositories.sessions import (
    apply_session_event,
    get_active_session,
    insert_session,
    list_sessions,
    preview_focused_ms,
)
from ...data.services.settle import undo_settlement
from ..dialogs import SettleDialog, describe_action
from ..theme import COLORS
from ..widgets import Card, Chip, GhostButton, H2, H3, Muted, Page, PrimaryButton, Row, Tiny, clear_layout


class FocusPage(Page):
    def __init__(self, window, parent=None):
        super().__init__("专注", "只算净专注。切走再回来，时间不会丢。", parent)
        self.win = window
        self.session: Optional[FocusSessionRecord] = None
        self.last_settlement = None
        self._last_touch_write = 0.0

        self.banner_card = Card(variant="cardAccent")
        self.banner_label = Muted("")
        self.banner_card.body.addWidget(self.banner_label)
        banner_buttons = Row()
        self.banner_settle = PrimaryButton("去结算")
        self.banner_settle.clicked.connect(self._open_settle)
        self.banner_discard = GhostButton("丢弃本次")
        self.banner_discard.clicked.connect(self._discard)
        banner_buttons.add(self.banner_settle)
        banner_buttons.add(self.banner_discard)
        banner_buttons.add(1)
        self.banner_card.body.addWidget(banner_buttons)
        self.banner_card.hide()
        self.add(self.banner_card)

        chooser = Card()
        chooser.body.addWidget(Tiny("从哪个场景开始"))
        pick_row = Row(spacing=10)
        self.template_combo = QComboBox()
        self.template_combo.setMinimumWidth(200)
        self.habit_combo = QComboBox()
        self.habit_combo.setMinimumWidth(200)
        pick_row.add(self.template_combo, 1)
        pick_row.add(self.habit_combo, 1)
        chooser.body.addWidget(pick_row)
        self.add(chooser)

        plan_card = Card()
        plan_card.body.addWidget(H3("这一轮的目标（可选）"))
        plan_row = Row(spacing=10)
        plan_row.add(Tiny("目标时长"))
        self.target_spin = QSpinBox()
        self.target_spin.setRange(0, 240)
        self.target_spin.setSingleStep(5)
        self.target_spin.setSuffix(" 分钟")
        self.target_spin.setSpecialValueText("不限")
        self.target_spin.setValue(45)
        plan_row.add(self.target_spin)
        self.remind_start = QCheckBox("开始时留一条提醒")
        self.remind_end = QCheckBox("到目标时长时提醒")
        plan_row.add(self.remind_start)
        plan_row.add(self.remind_end)
        plan_row.add(1)
        plan_card.body.addWidget(plan_row)
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("这一轮要做什么（可选；也可以点下面的建议）")
        plan_card.body.addWidget(self.note_edit)
        self.start_button = PrimaryButton("开始专注")
        self.start_button.setObjectName("primaryHero")
        self.start_button.clicked.connect(self._start)
        start_row = Row()
        start_row.add(self.start_button)
        start_row.add(1)
        plan_card.body.addWidget(start_row)
        plan_card.body.addWidget(
            Muted(
                "提醒只在程序运行时生效，到点写入收件箱并在状态栏提示；"
                "不注册系统计划任务，关闭程序后不会提醒。"
            )
        )
        self.add(plan_card)

        self.suggest_card = Card(variant="soft")
        self.suggest_card.body.addWidget(H3("可以这样开始"))
        self.suggest_box = QVBoxLayout()
        self.suggest_box.setSpacing(4)
        self.suggest_card.body.addLayout(self.suggest_box)
        self.add(self.suggest_card)

        timer_card = Card()
        timer_card.body.setSpacing(6)
        self.state_label = Tiny("准备好就开始")
        self.timer_label = QLabel("00:00")
        self.timer_label.setObjectName("timer")
        self.timer_label.setStyleSheet(f"color: {COLORS['ink']};")
        self.hint_label = Muted("净专注不含暂停；数字只来自时间戳重算。")
        timer_card.body.addWidget(self.state_label)
        timer_card.body.addWidget(self.timer_label)
        timer_card.body.addWidget(self.hint_label)

        buttons = Row(spacing=10)
        self.pause_button = GhostButton("暂停")
        self.pause_button.clicked.connect(self._pause)
        self.resume_button = PrimaryButton("继续")
        self.resume_button.clicked.connect(self._resume)
        self.end_button = GhostButton("结束并结算")
        self.end_button.clicked.connect(self._end)
        buttons.add(self.pause_button)
        buttons.add(self.resume_button)
        buttons.add(self.end_button)
        buttons.add(1)
        timer_card.body.addWidget(buttons)
        self.add(timer_card)

        self.preview_card = Card(variant="soft")
        self.preview_card.body.addWidget(H3("结束后按规则会自动记录"))
        self.preview_box = QVBoxLayout()
        self.preview_box.setSpacing(4)
        self.preview_card.body.addLayout(self.preview_box)
        self.add(self.preview_card)

        self.result_card = Card(variant="cardAccent")
        self.result_label = QLabel("")
        self.result_label.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.result_card.body.addWidget(self.result_label)
        result_buttons = Row()
        self.undo_button = GhostButton("撤销这次自动记账")
        self.undo_button.clicked.connect(self._undo_last)
        result_buttons.add(self.undo_button)
        result_buttons.add(1)
        self.add(self.result_card)
        self.result_card.hide()

        self.add_stretch()

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)

    # ---------- 数据刷新 ----------
    def reload(self) -> None:
        self._reload_choices()
        self._render_suggestions()
        self.session = get_active_session(self.win.db)
        self._sync_from_session()
        if self.session and self.session.state in ("running", "paused"):
            self.timer.start()
        else:
            self.timer.stop()

    def _render_suggestions(self) -> None:
        clear_layout(self.suggest_box)
        now = self.win.now_ms()
        sessions = list_sessions(self.win.db, now - 7 * 24 * 60 * 60 * 1000, now)
        habits = list_habits(self.win.db)
        suggestions = build_suggestions(
            now, self.win.settings.tz_offset_minutes, sessions, habits
        )
        for suggestion in suggestions:
            row = Row(spacing=8)
            chip = Chip(suggestion.label)
            chip.setToolTip(suggestion.detail)
            chip.clicked.connect(
                lambda _checked, s=suggestion: self._adopt_suggestion(s)
            )
            row.add(chip)
            row.add(Muted(suggestion.detail), 1)
            self.suggest_box.addWidget(row)

    def _adopt_suggestion(self, suggestion) -> None:
        if suggestion.kind == "duration" and suggestion.minutes:
            self.target_spin.setValue(int(suggestion.minutes))
            self.win.status(f"已采用建议：专注 {suggestion.minutes} 分钟。")
        elif suggestion.kind == "habit" and suggestion.habit_id:
            index = self.habit_combo.findData(suggestion.habit_id)
            if index >= 0:
                self.habit_combo.setCurrentIndex(index)
                self.win.status(f"已选中习惯：{self.habit_combo.currentText()}。")
        else:
            self.note_edit.setText(suggestion.detail)
            self.win.status("已把建议写进这一轮的说明。")

    def _reload_choices(self) -> None:
        current_template = self.template_combo.currentData()
        current_habit = self.habit_combo.currentData()
        self.template_combo.blockSignals(True)
        self.habit_combo.blockSignals(True)
        self.template_combo.clear()
        self.habit_combo.clear()
        from ...data.repositories.habits import list_templates

        self.template_combo.addItem("不绑定模板", None)
        for template in list_templates(self.win.db):
            self.template_combo.addItem(template.name, template.id)
        self.habit_combo.addItem("不绑定习惯", None)
        for habit in list_habits(self.win.db):
            self.habit_combo.addItem(habit.name, habit.id)
        if current_template:
            index = self.template_combo.findData(current_template)
            if index >= 0:
                self.template_combo.setCurrentIndex(index)
        if current_habit:
            index = self.habit_combo.findData(current_habit)
            if index >= 0:
                self.habit_combo.setCurrentIndex(index)
        self.template_combo.blockSignals(False)
        self.habit_combo.blockSignals(False)

    def _sync_from_session(self) -> None:
        session = self.session
        if session and session.state in ("settling", "pendingReview"):
            self.banner_label.setText(
                "上次计时中断，已停在最后活跃时刻。确认结束时间后再保存；不会自动入账。"
                if session.state == "pendingReview"
                else "这次专注已请求结束，但还没保存。"
            )
            self.banner_card.show()
        else:
            self.banner_card.hide()

        active = session is not None and session.state in ("running", "paused")
        self.start_button.setVisible(not active)
        self.pause_button.setVisible(active and session.state == "running")
        self.resume_button.setVisible(active and session.state == "paused")
        self.end_button.setVisible(active)
        for widget in (
            self.template_combo,
            self.habit_combo,
            self.target_spin,
            self.remind_start,
            self.remind_end,
            self.note_edit,
        ):
            widget.setEnabled(not active)
        self.suggest_card.setEnabled(not active)

        if not active:
            self.state_label.setText("准备好就开始" if session is None else "上次的专注已收尾")
            self.timer_label.setText("00:00")
            self.hint_label.setText("净专注不含暂停；数字只来自时间戳重算。")
            self._render_preview(0)
            return

        self._tick(force=True)

    def _tick(self, force: bool = False) -> None:
        session = self.session
        if session is None or session.state not in ("running", "paused"):
            return
        if not force and not self.isVisible():
            return
        now = self.win.now_ms()
        display = preview_focused_ms(session, now)
        self.timer_label.setText(format_duration(display))
        if session.state == "paused":
            paused = compute_paused_ms(session.paused_intervals, now)
            self.state_label.setText(f"已暂停 {format_duration(paused)} · 净专注停在 {format_duration(display)}")
        else:
            self.state_label.setText("专注中 · 可以随时暂停")
        self._render_preview(display)

        if time.monotonic() - self._last_touch_write >= 15:
            try:
                self.session = apply_session_event(
                    self.win.db, session, {"type": "TOUCH", "at_ms": now}
                )
                self._last_touch_write = time.monotonic()
            except Exception:  # noqa: BLE001 - 心跳失败不打断计时
                pass

    def _render_preview(self, focused_ms: int) -> None:
        clear_layout(self.preview_box)
        rules = list_rules(self.win.db)
        effects = plan_rule_effects(
            rules,
            {
                "id": self.session.id if self.session else "preview",
                "type": "focus.committed",
                "at_ms": self.win.now_ms(),
                "template_id": self.session.template_id if self.session else None,
                "habit_id": self.session.habit_id if self.session else None,
                "focused_ms": focused_ms,
            },
            self.win.settings.rates,
        ).effects
        if not effects:
            self.preview_box.addWidget(Muted("现在没有启用中的规则，结束后只记录专注本身。"))
            return
        for effect in effects:
            row = Row()
            row.add(Muted(describe_action(effect.action)))
            row.add(1)
            self.preview_box.addWidget(row)

    # ---------- 操作 ----------
    def _start(self) -> None:
        now = self.win.now_ms()
        minutes = int(self.target_spin.value())
        session = create_session(
            {
                "id": new_id("fs", now),
                "now_ms": now,
                "elapsed_ms": int(time.monotonic() * 1000),
                "template_id": self.template_combo.currentData(),
                "habit_id": self.habit_combo.currentData(),
                "target_ms": minutes * 60_000 if minutes > 0 else None,
                "remind_start": self.remind_start.isChecked(),
                "remind_end": self.remind_end.isChecked(),
                "remark": self.note_edit.text().strip() or None,
            }
        )
        insert_session(self.win.db, session)
        self.session = session
        self._last_touch_write = time.monotonic()
        self.result_card.hide()
        self.win.status("开始专注。计时以时间戳为准，切走也不会丢。")
        self._sync_from_session()
        self.timer.start()

    def _pause(self) -> None:
        if not self.session:
            return
        self.session = apply_session_event(
            self.win.db, self.session, {"type": "PAUSE", "at_ms": self.win.now_ms()}
        )
        self._sync_from_session()

    def _resume(self) -> None:
        if not self.session:
            return
        self.session = apply_session_event(
            self.win.db, self.session, {"type": "RESUME", "at_ms": self.win.now_ms()}
        )
        self._sync_from_session()

    def _end(self) -> None:
        if not self.session:
            return
        self.session = apply_session_event(
            self.win.db, self.session, {"type": "REQUEST_END", "at_ms": self.win.now_ms()}
        )
        self.timer.stop()
        self._open_settle()

    def _open_settle(self) -> None:
        if not self.session:
            return
        dialog = SettleDialog(
            self.win.db,
            self.session,
            self.win.settings.rates,
            self.win.settings.tz_offset_minutes,
            list_rules(self.win.db),
            self,
        )
        dialog.exec_()
        if dialog.saved and dialog.result:
            self.last_settlement = dialog.result
            self.result_label.setText(
                f"已保存 {format_duration(dialog.result.focused_ms)} · "
                f"自动执行 {len(dialog.result.effects)} 条规则"
            )
            self.result_card.show()
            self.session = None
            self.win.refresh_all()
            self.win.status("结算已保存。可以撤销自动记账。", self._undo_last)
        elif dialog.discarded:
            self.session = None
            self.win.status("这次专注已丢弃，没有入账。")
            self.win.refresh_all()
        else:
            self.session = get_active_session(self.win.db)
            self._sync_from_session()

    def _discard(self) -> None:
        if not self.session:
            return
        self.session = apply_session_event(
            self.win.db, self.session, {"type": "DISCARD", "at_ms": self.win.now_ms()}
        )
        self.session = None
        self.result_card.hide()
        self.timer.stop()
        self.win.status("已丢弃这次专注。")
        self.win.refresh_all()

    def _undo_last(self) -> None:
        if not self.last_settlement:
            return
        count = undo_settlement(
            self.win.db, self.last_settlement.session_id, self.win.now_ms()
        )
        self.result_card.hide()
        self.last_settlement = None
        self.win.status(f"已撤销 {count} 条自动记账（专注记录本身保留）。")
        self.win.refresh_all()

    # ---------- 回前台 ----------
    def on_window_activated(self) -> None:
        if not self.session or self.session.state not in ("running", "paused"):
            return
        start_elapsed = self.session.start_elapsed_ms
        if start_elapsed is None:
            return
        wall = self.win.now_ms() - self.session.start_ms
        elapsed = int(time.monotonic() * 1000) - start_elapsed
        verdict = evaluate_dual_clock(
            {
                "wall_delta_ms": wall,
                "elapsed_delta_ms": elapsed,
                "reboot_detected": elapsed < 0,
            }
        )
        if verdict.clock_anomaly:
            self.session.clock_anomaly = True
            apply_session_event(
                self.win.db,
                self.session,
                {"type": "TOUCH", "at_ms": self.win.now_ms()},
            )
            self.win.status(f"计时提示：{verdict.reason}")
        self._tick(force=True)
