"""记账与打卡写入路径。

记账：一条本地 INSERT，函数返回即代表「已落盘」——中间没有网络、没有二次确认。
"""

from dataclasses import dataclass, field
from typing import List, Optional

from ...core.config.rates import RatesConfig
from ...core.dates import local_date_of
from ...core.rules.engine import RuleRecord, plan_rule_effects
from ..db import Database
from ..repositories.habits import get_habit, upsert_checkin
from ..repositories.ledger import (
    attach_rule_run_result,
    claim_rule_run,
    insert_txn,
    soft_delete_txn,
)
from .effects import apply_planned_action


@dataclass
class QuickEntryResult:
    txn: object
    effects: List[dict] = field(default_factory=list)


def quick_entry(
    db: Database,
    amount_cents: int,
    now_ms: int,
    tz_offset_minutes: int,
    category_id: Optional[str] = None,
    category_name: Optional[str] = None,
    is_impulse: bool = False,
    impulse_side: Optional[str] = None,
    impulse_text: Optional[str] = None,
    occurred_at: Optional[int] = None,
    tag_ids: Optional[List[str]] = None,
    remark: Optional[str] = None,
    template_id: Optional[str] = None,
    rules: Optional[List[RuleRecord]] = None,
) -> QuickEntryResult:
    with db.transaction():
        occurred = occurred_at if occurred_at is not None else now_ms
        local_date = local_date_of(occurred, tz_offset_minutes)

        txn = insert_txn(
            db,
            {
                "amount_cents": max(0, int(amount_cents)),
                "type": "zero" if amount_cents == 0 else "expense",
                "category_id": category_id,
                "category_name": category_name,
                "is_impulse": is_impulse,
                "impulse_side": impulse_side,
                "impulse_text": impulse_text,
                "occurred_at": occurred,
                "local_date": local_date,
                "now_ms": now_ms,
                "source": "manual",
                "template_id": template_id,
                "tag_ids": tag_ids or [],
                "remark": remark,
            },
        )

        effects = _run_rules(
            db,
            rules or [],
            {
                "id": txn.id,
                "at_ms": occurred,
                "local_date": local_date,
                "now_ms": now_ms,
                "template_id": template_id,
                "category_id": category_id,
            },
            rates=None,
        )
        return QuickEntryResult(txn=txn, effects=effects)


def undo_quick_entry(db: Database, txn_id: str, now_ms: int) -> None:
    """撤销：软删，导出里仍能看到（deleted_at 标记）。"""
    soft_delete_txn(db, txn_id, now_ms)


@dataclass
class CheckinResult:
    checkin_id: str
    created: bool
    effects: List[dict] = field(default_factory=list)


def checkin_habit(
    db: Database,
    habit_id: str,
    local_date: str,
    now_ms: int,
    rules: List[RuleRecord],
    rates: RatesConfig,
    status: str = "done",
    remark: Optional[str] = None,
) -> CheckinResult:
    """打卡：就地完成、唯一索引幂等；只有新建且 done 才触发规则。"""
    with db.transaction():
        checkin, created = upsert_checkin(
            db,
            habit_id=habit_id,
            local_date=local_date,
            now_ms=now_ms,
            status=status,
            source="manual",
            remark=remark,
        )
        if not created or checkin.status != "done" or not rules:
            return CheckinResult(checkin_id=checkin.id, created=created, effects=[])

        habit = get_habit(db, habit_id)
        effects = _run_rules(
            db,
            rules,
            {
                "id": checkin.id,
                "at_ms": now_ms,
                "local_date": local_date,
                "now_ms": now_ms,
                "template_id": habit.template_id if habit else None,
                "habit_id": habit_id,
            },
            rates=rates,
        )
        return CheckinResult(checkin_id=checkin.id, created=created, effects=effects)


def _run_rules(db: Database, rules: List[RuleRecord], ctx: dict, rates: Optional[RatesConfig]) -> List[dict]:
    if not rules:
        return []
    effective_rates = rates or RatesConfig(
        time_asset_yield_per_hour=1,
        savings_cents_per_hour=0,
        entertainment_minutes_per_focused_hour=0,
        budget_cents_per_focused_hour=0,
    )
    event_type = "checkin.done" if ctx.get("habit_id") else "txn.created"
    plan = plan_rule_effects(
        rules,
        {
            "id": ctx["id"],
            "type": event_type,
            "at_ms": ctx["at_ms"],
            "template_id": ctx.get("template_id"),
            "habit_id": ctx.get("habit_id"),
            "category_id": ctx.get("category_id"),
        },
        effective_rates,
        ctx["now_ms"],
    )

    applied: List[dict] = []
    for effect in plan.effects:
        claimed = claim_rule_run(
            db,
            run_id=effect.run_id,
            rule_id=effect.rule_id,
            trigger_event_id=ctx["id"],
            result_type=effect.action["kind"],
            now_ms=ctx["now_ms"],
        )
        if not claimed:
            continue
        result_id = apply_planned_action(
            db,
            effect.action,
            {
                "now_ms": ctx["now_ms"],
                "local_date": ctx["local_date"],
                "run_id": effect.run_id,
                "template_id": ctx.get("template_id"),
            },
        )
        attach_rule_run_result(db, effect.run_id, result_id)
        applied.append(
            {
                "rule_id": effect.rule_id,
                "run_id": effect.run_id,
                "result_type": effect.action["kind"],
                "result_id": result_id,
            }
        )
    return applied
