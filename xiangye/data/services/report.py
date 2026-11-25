"""周报查询层：只做取数与映射，聚合与文案全在 core（纯函数、可测）。"""

from typing import Optional

from ...core.dates import add_days, local_date_of, local_date_start_ms, week_start_of
from ...core.report.weekly import WeeklyReport, build_weekly_report
from ..db import Database
from ..repositories.habits import list_checkins, list_habits
from ..repositories.ledger import list_txns
from ..repositories.sessions import list_sessions


def load_weekly_report(
    db: Database,
    week_start: str,
    tz_offset_minutes: int,
    budget_limit_cents: Optional[int] = None,
) -> WeeklyReport:
    normalized = week_start_of(week_start)
    week_end = add_days(normalized, 6)
    from_ms = local_date_start_ms(normalized, tz_offset_minutes)
    to_ms = local_date_start_ms(add_days(week_end, 1), tz_offset_minutes)

    sessions = [
        {
            "local_date": local_date_of(session.start_ms, tz_offset_minutes),
            "focused_ms": session.focused_ms or 0,
        }
        for session in list_sessions(db, from_ms, to_ms)
    ]

    checkins = [
        {"habit_id": c.habit_id, "local_date": c.local_date, "status": c.status}
        for c in list_checkins(db, normalized, week_end)
    ]

    transactions = [
        {
            "local_date": txn.local_date,
            "amount_cents": txn.amount_cents,
            "category_id": txn.category_id,
            "category_name": txn.category_name or "未分类",
            "type": txn.type,
            "is_impulse": txn.is_impulse,
        }
        for txn in list_txns(db, normalized, week_end)
    ]

    habit_targets = [
        {"habit_id": h.id, "cadence": h.cadence, "target_per_week": h.target_per_week}
        for h in list_habits(db)
    ]

    return build_weekly_report(
        {
            "week_start": normalized,
            "sessions": sessions,
            "checkins": checkins,
            "transactions": transactions,
            "habit_targets": habit_targets,
            "budget_limit_cents": budget_limit_cents,
        }
    )
