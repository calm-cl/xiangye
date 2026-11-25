"""收件箱扫描（§8.5.4）：在启动 / 窗口重新激活 / 跨天时调用。

不需要后台任务——条目是「算出来的」，不是「推过来的」。
"""

from typing import List, Optional

from ...core.dates import add_days, local_date_of, local_date_start_ms, week_start_of
from ...core.reminders.sweep import SweepInput, sweep_reminders
from ..db import Database
from ..repositories.habits import list_checkins, list_habits
from ..repositories.ledger import list_txns, upsert_reminder


def sweep_inbox(
    db: Database,
    today: str,
    now_ms: int,
    tz_offset_minutes: int,
    budget_limit_cents: Optional[int] = None,
    focus_goal_ms: Optional[int] = None,
) -> dict:
    week_start = week_start_of(today)
    week_end = add_days(week_start, 6)
    habits = list_habits(db)
    checkins = list_checkins(db, add_days(today, -60), today)

    budget = None
    if budget_limit_cents and budget_limit_cents > 0:
        spent = sum(
            txn.amount_cents
            for txn in list_txns(db, week_start, week_end)
            if txn.type == "expense"
        )
        budget = {
            "label": "本周",
            "period_start": week_start,
            "period_end": week_end,
            "limit_cents": budget_limit_cents,
            "spent_cents": spent,
        }

    focus_goal = None
    if focus_goal_ms and focus_goal_ms > 0:
        from_ms = local_date_start_ms(week_start, tz_offset_minutes)
        to_ms = local_date_start_ms(add_days(week_end, 1), tz_offset_minutes)
        row = db.get(
            "SELECT SUM(focused_ms) AS total FROM focus_session "
            "WHERE state = 'committed' AND start_ms >= ? AND start_ms < ? AND deleted_at IS NULL",
            [from_ms, to_ms],
        )
        focus_goal = {
            "week_start": week_start,
            "today": today,
            "goal_ms": focus_goal_ms,
            "focused_ms": row["total"] or 0 if row else 0,
        }

    drafts = sweep_reminders(
        SweepInput(
            today=today,
            habits=[
                {
                    "id": h.id,
                    "name": h.name,
                    "cadence": h.cadence,
                    "target_per_week": h.target_per_week,
                    "created_at_local_date": local_date_of(h.created_at, tz_offset_minutes),
                    "archived": h.archived_at is not None,
                }
                for h in habits
            ],
            checkins=[
                {"habit_id": c.habit_id, "local_date": c.local_date, "status": c.status}
                for c in checkins
            ],
            budget=budget,
            focus_goal=focus_goal,
        )
    )

    inserted = 0
    with db.transaction():
        for draft in drafts:
            if upsert_reminder(
                db,
                {
                    "kind": draft.kind,
                    "severity": draft.severity,
                    "ref_type": draft.ref_type,
                    "ref_id": draft.ref_id,
                    "title": draft.title,
                    "body": draft.body,
                    "period_key": draft.period_key,
                },
                now_ms,
            ):
                inserted += 1

    return {"drafts": drafts, "inserted": inserted}
