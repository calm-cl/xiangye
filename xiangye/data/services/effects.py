"""把规则规划出来的动作落库；返回新建记录的 id（提醒返回 None）。"""

from typing import Optional

from ..db import Database
from ..repositories.ledger import (
    insert_time_asset_entry,
    insert_txn,
    upsert_reminder,
)


def apply_planned_action(db: Database, action: dict, ctx: dict) -> Optional[str]:
    kind = action["kind"]

    if kind == "txn.create":
        txn = insert_txn(
            db,
            {
                "amount_cents": action["amount_cents"],
                "type": action["txn_type"],
                "category_id": action.get("category_id"),
                "category_name": None,
                "is_impulse": action.get("is_impulse", False),
                "occurred_at": action.get("occurred_at"),
                "local_date": ctx["local_date"],
                "now_ms": ctx["now_ms"],
                "source": "rule",
                "rule_run_id": ctx["run_id"],
                "template_id": ctx.get("template_id"),
            },
        )
        return txn.id

    if kind == "timeAsset.deposit":
        entry = insert_time_asset_entry(
            db,
            delta_ms=action["delta_ms"],
            reason="focus_credit",
            now_ms=ctx["now_ms"],
            ref_id=ctx["run_id"],
        )
        return entry.id

    if kind == "savings.deposit":
        txn = insert_txn(
            db,
            {
                "amount_cents": action["amount_cents"],
                "type": "savings",
                "local_date": ctx["local_date"],
                "now_ms": ctx["now_ms"],
                "source": "rule",
                "rule_run_id": ctx["run_id"],
                "goal_id": action["goal_id"],
                "template_id": ctx.get("template_id"),
            },
        )
        return txn.id

    if kind == "reminder.create":
        upsert_reminder(
            db,
            {
                "kind": action["reminder_kind"],
                "severity": action["severity"],
                "ref_type": "rule",
                "ref_id": ctx["run_id"],
                "title": action["title"],
                "body": action["body"],
                "period_key": ctx["local_date"],
            },
            ctx["now_ms"],
        )
        return None

    return None
