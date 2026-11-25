"""启动与设置：恢复孤儿会话、读写设置（meta 表）、本地日期。"""

import datetime
import json
from dataclasses import dataclass
from typing import Callable, Optional

from ...core.config.rates import DEFAULT_RATES, RatesConfig, rates_to_dict, with_rates
from ...core.dates import local_date_of
from ...core.timer.recover_session import RecoveryResult, recover_session
from ..db import Database
from ..repositories.sessions import get_active_session, save_session

SETTINGS_KEY = "app_settings"
WEEK_BUDGET_KEY = "week_budget_cents"
FOCUS_GOAL_KEY = "focus_goal_ms"


@dataclass
class AppSettings:
    tz_offset_minutes: int
    rates: RatesConfig
    week_budget_cents: Optional[int] = None
    focus_goal_ms: Optional[int] = None


def system_tz_offset_minutes(now_ms: Optional[int] = None) -> int:
    """本机当前时区偏移（分钟，东八区 = 480）。"""
    stamp = (now_ms if now_ms is not None else int(datetime.datetime.now().timestamp() * 1000)) / 1000
    offset = datetime.datetime.fromtimestamp(stamp).astimezone().utcoffset()
    return int(offset.total_seconds() // 60) if offset else 0


def load_settings(db: Database) -> AppSettings:
    raw = db.get_meta(SETTINGS_KEY)
    tz = system_tz_offset_minutes()
    rates = DEFAULT_RATES
    budget = None
    goal = None
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        tz = int(data.get("tz_offset_minutes", tz))
        rates = with_rates(data.get("rates") or {})
        budget = data.get("week_budget_cents")
        goal = data.get("focus_goal_ms")
    return AppSettings(
        tz_offset_minutes=tz,
        rates=rates,
        week_budget_cents=int(budget) if budget else None,
        focus_goal_ms=int(goal) if goal else None,
    )


def save_settings(db: Database, settings: AppSettings) -> None:
    with db.transaction():
        db.set_meta(
            SETTINGS_KEY,
            json.dumps(
                {
                    "tz_offset_minutes": settings.tz_offset_minutes,
                    "rates": rates_to_dict(settings.rates),
                    "week_budget_cents": settings.week_budget_cents,
                    "focus_goal_ms": settings.focus_goal_ms,
                },
                ensure_ascii=False,
            ),
        )


def today_of(now_ms: int, tz_offset_minutes: int) -> str:
    return local_date_of(now_ms, tz_offset_minutes)


def active_session_of(db: Database):
    return get_active_session(db)


def recover_on_launch(
    db: Database, now_ms: int, format_time: Optional[Callable[[float], str]] = None
) -> Optional[RecoveryResult]:
    """启动扫描：运行中被杀 → pendingReview；暂停中被杀 → 静默回填。"""
    session = get_active_session(db)
    if session is None:
        return None
    result = recover_session(session, now_ms, format_time)
    if result.action != "none":
        save_session(db, result.session)
    return result
