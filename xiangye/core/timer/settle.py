"""结算计算（§5.9 第 2 步）。纯函数、幂等：

同一会话 + 同一结束时间多次调用结果一致。
"""

import math
from dataclasses import dataclass

from ..types import FocusSessionRecord
from .compute_focused_ms import compute_focused_ms


@dataclass
class SettlementPlan:
    end_ms: int
    focused_ms: int
    clock_anomaly: bool
    adjusted: bool


def plan_settlement(session: FocusSessionRecord, requested_end_ms: float) -> SettlementPlan:
    end_ms = max(session.start_ms, int(math.floor(requested_end_ms)))
    computed = compute_focused_ms(session.start_ms, session.paused_intervals, end_ms)
    span = max(0, end_ms - session.start_ms)
    floor_value = max(computed, session.max_observed_ms)
    focused_ms = int(min(span, floor_value))
    # 观测值高于当前可算值 = 期间出现过时钟回拨或结束时间被调短。
    inconsistent = session.max_observed_ms > computed

    return SettlementPlan(
        end_ms=end_ms,
        focused_ms=focused_ms,
        clock_anomaly=session.clock_anomaly or inconsistent,
        adjusted=focused_ms != computed,
    )


def paused_total_ms(session: FocusSessionRecord, at_ms: float) -> int:
    """无用户输入时的提示时长（结算页顶部一行「含暂停 X」用）。"""
    total = 0.0
    for iv in session.paused_intervals:
        end = max(iv.start_ms, at_ms) if iv.end_ms is None else iv.end_ms
        total += max(0, end - iv.start_ms)
    return int(total)
