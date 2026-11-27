"""规则引擎（§6）：只做「单一触发 → 单一动作」。

本模块不写库，只规划副作用；执行由 data 层在事务里完成。
幂等键 run_id = f"{rule_id}@{event_id}"，对应 rule_run 的唯一索引。
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional

from ..config.rates import RatesConfig

TRIGGERS = ("checkin.done", "focus.committed", "txn.created")
ACTIONS = ("txn.create", "timeAsset.deposit", "savings.deposit", "reminder.create")


@dataclass
class RuleRecord:
    id: str
    name: str
    trigger_type: str
    trigger_ref_id: Optional[str]
    action_type: str
    action_payload: dict
    enabled: bool
    created_at: int
    updated_at: int
    deleted_at: Optional[int] = None


@dataclass
class PlannedEffect:
    rule_id: str
    run_id: str
    action: dict


@dataclass
class RulePlan:
    effects: List[PlannedEffect] = field(default_factory=list)
    skipped: List[dict] = field(default_factory=list)


def _non_negative_number(value):
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value if value >= 0 else None


def _text(value):
    return value if isinstance(value, str) and value.strip() else None


def _js_round(value: float) -> int:
    return int(math.floor(value + 0.5))


def _matches_trigger(rule: RuleRecord, event: dict) -> bool:
    if rule.trigger_type != event.get("type"):
        return False
    if rule.trigger_ref_id is None:
        return True
    return rule.trigger_ref_id in (
        event.get("habit_id"),
        event.get("template_id"),
        event.get("category_id"),
    )


def plan_rule_effects(
    rules: List[RuleRecord],
    event: dict,
    rates: RatesConfig,
    now_ms: int = 0,
) -> RulePlan:
    plan = RulePlan()

    for rule in rules:
        if not rule.enabled or not _matches_trigger(rule, event):
            continue

        # 矩阵外：记账触发记账会自我放大，明确禁止。
        if rule.trigger_type == "txn.created" and rule.action_type == "txn.create":
            plan.skipped.append({"rule_id": rule.id, "reason": "不允许「记账触发记账」"})
            continue

        payload = rule.action_payload or {}
        run_id = f"{rule.id}@{event.get('id')}"
        focused_ms = _non_negative_number(event.get("focused_ms"))
        payload_minutes = _non_negative_number(payload.get("minutes"))
        source_ms = focused_ms if focused_ms is not None else (
            payload_minutes * 60_000 if payload_minutes is not None else 0
        )

        if rule.action_type == "txn.create":
            amount = _non_negative_number(payload.get("amountCents"))
            amount = _js_round(amount if amount is not None else 0)
            category_id = _text(payload.get("categoryId")) or event.get("category_id")
            txn_type = "zero" if amount == 0 else (
                "savings" if payload.get("type") == "savings" else "expense"
            )
            plan.effects.append(
                PlannedEffect(
                    rule_id=rule.id,
                    run_id=run_id,
                    action={
                        "kind": "txn.create",
                        "amount_cents": amount,
                        "category_id": category_id,
                        "txn_type": txn_type,
                        "is_impulse": False,
                        "occurred_at": event.get("at_ms"),
                    },
                )
            )
            continue

        if rule.action_type == "timeAsset.deposit":
            ratio = _non_negative_number(payload.get("ratio"))
            if ratio is None:
                ratio = rates.time_asset_yield_per_hour
            delta_ms = int(math.floor(source_ms * ratio))
            if delta_ms <= 0:
                plan.skipped.append({"rule_id": rule.id, "reason": "没有可入账的专注时长"})
                continue
            plan.effects.append(
                PlannedEffect(
                    rule_id=rule.id,
                    run_id=run_id,
                    action={"kind": "timeAsset.deposit", "delta_ms": delta_ms, "reason": "focus_credit"},
                )
            )
            continue

        if rule.action_type == "savings.deposit":
            goal_id = _text(payload.get("goalId"))
            if not goal_id:
                plan.skipped.append({"rule_id": rule.id, "reason": "规则缺少 savingsGoalId"})
                continue
            per_hour = _non_negative_number(payload.get("centsPerHour"))
            if per_hour is None:
                per_hour = rates.savings_cents_per_hour
            amount = _js_round((source_ms / 3_600_000) * per_hour)
            if amount <= 0:
                plan.skipped.append({"rule_id": rule.id, "reason": "按比率折算金额为 0"})
                continue
            plan.effects.append(
                PlannedEffect(
                    rule_id=rule.id,
                    run_id=run_id,
                    action={"kind": "savings.deposit", "goal_id": goal_id, "amount_cents": amount},
                )
            )
            continue

        if rule.action_type == "reminder.create":
            title = _text(payload.get("title"))
            body = _text(payload.get("body"))
            reminder_kind = _text(payload.get("reminderKind"))
            severity = _text(payload.get("severity")) or "normal"
            if not title or not body or not reminder_kind:
                plan.skipped.append({"rule_id": rule.id, "reason": "提醒类规则缺少标题/正文/类型"})
                continue
            plan.effects.append(
                PlannedEffect(
                    rule_id=rule.id,
                    run_id=run_id,
                    action={
                        "kind": "reminder.create",
                        "reminder_kind": reminder_kind,
                        "severity": severity,
                        "title": title,
                        "body": body,
                    },
                )
            )
            continue

        plan.skipped.append({"rule_id": rule.id, "reason": f"不支持的动作 {rule.action_type}"})

    return plan
