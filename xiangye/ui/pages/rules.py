"""规则页：一条规则一件事，可随时关闭；历史执行可回溯。"""

from PyQt5.QtWidgets import QLabel, QVBoxLayout, QWidget

from ...core.money import format_cents
from ...data.repositories.habits import list_savings_goals
from ...data.repositories.ledger import list_rules, set_rule_enabled
from ..dialogs import RuleDialog
from ..widgets import Card, Chip, GhostButton, H2, Muted, Page, Row, Tiny, clear_layout

TRIGGER_TEXT = {
    "focus.committed": "专注结束",
    "checkin.done": "完成打卡",
    "txn.created": "记了一笔",
}
ACTION_TEXT = {
    "timeAsset.deposit": "存入时间资产",
    "savings.deposit": "存入目标储蓄",
    "txn.create": "记一笔",
    "reminder.create": "创建提醒",
}


class VStack(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(3)


def describe(rule, ref_name=None) -> str:
    payload = rule.action_payload or {}
    trigger = TRIGGER_TEXT.get(rule.trigger_type, rule.trigger_type)
    action = ACTION_TEXT.get(rule.action_type, rule.action_type)
    detail = ""
    if rule.action_type == "savings.deposit":
        cents = payload.get("centsPerHour")
        detail = f"，{format_cents(int(cents))}/小时" if cents is not None else ""
    elif rule.action_type == "txn.create":
        detail = f"，{format_cents(int(payload.get('amountCents') or 0))}"
    elif rule.action_type == "timeAsset.deposit":
        detail = f"，比率 {payload.get('ratio', 1)}"
    elif rule.action_type == "reminder.create":
        detail = f"，{payload.get('title', '')}"
    target = f"（{ref_name or rule.trigger_ref_id}）" if rule.trigger_ref_id else ""
    return f"{trigger}{target} → {action}{detail}"


class RulesPage(Page):
    def __init__(self, window, parent=None):
        super().__init__("规则", "单一触发 → 单一动作。关掉即刻生效，历史执行可回溯。", parent)
        self.win = window

        toolbar = Row()
        toolbar.add(H2("当前规则"))
        toolbar.add(1)
        new_rule = GhostButton("新建规则")
        new_rule.clicked.connect(self._new_rule)
        toolbar.add(new_rule)
        self.add(toolbar)

        self.rules_card = Card()
        self.rules_box = QVBoxLayout()
        self.rules_box.setSpacing(10)
        self.rules_card.body.addLayout(self.rules_box)
        self.add(self.rules_card)

        note = Card(variant="soft")
        note.body.addWidget(H2("边界说明"))
        note.body.addWidget(
            Muted("不允许「记账触发记账」，避免自我放大。撤销结算会写反向流水，不删除历史。")
        )
        self.add(note)
        self.add_stretch()

    def reload(self) -> None:
        clear_layout(self.rules_box)
        rules = list_rules(self.win.db, only_enabled=False)
        from ...data.repositories.habits import list_habits, list_templates

        names = {h.id: h.name for h in list_habits(self.win.db, include_archived=True)}
        names.update({t.id: t.name for t in list_templates(self.win.db)})
        if not rules:
            self.rules_box.addWidget(Muted("还没有规则。可以先在设置里启用示例模板。"))
            return
        for rule in rules:
            row = Row(spacing=10)
            toggle = Chip("已启用" if rule.enabled else "已停用", checked=rule.enabled)
            toggle.setMinimumWidth(64)
            toggle.clicked.connect(lambda _checked, r=rule: self._toggle(r.id, not r.enabled))
            row.add(toggle)
            text = VStack()
            name = QLabel(rule.name)
            name.setStyleSheet("font-size: 13px; font-weight: 600;")
            text.layout_.addWidget(name)
            text.layout_.addWidget(
                Tiny(describe(rule, names.get(rule.trigger_ref_id) if rule.trigger_ref_id else None))
            )
            row.add(text, 1)
            self.rules_box.addWidget(row)

    def _toggle(self, rule_id: str, enabled: bool) -> None:
        set_rule_enabled(self.win.db, rule_id, enabled, self.win.now_ms())
        self.win.status("规则已开启。" if enabled else "规则已关闭，后续不再执行。")
        self.win.refresh_all()

    def _new_rule(self) -> None:
        if not list_savings_goals(self.win.db):
            self.win.status("提示：存钱类规则需要先有储蓄目标（示例模板会带一个）。")
        dialog = RuleDialog(self.win.db, self)
        if dialog.exec_():
            self.win.status("规则已创建。")
            self.win.refresh_all()
