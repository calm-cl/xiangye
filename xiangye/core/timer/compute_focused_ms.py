"""计时真源：给定开始时刻、暂停区间与「现在」，返回真实已专注毫秒数。

契约（§5.3）：
- 纯函数：无 IO、不读系统时钟、无副作用；任意时刻可重算。
- 不变量：0 <= 结果 <= max(0, now - start)；任何输入都不返回负数。
- NaN / Infinity 输入不抛错，返回确定值。
- 与区间顺序无关；重复区间不重复扣除；相邻区间与合并后等价。
"""

import math
from typing import Iterable, Optional

from ..types import PauseInterval
from .merge_intervals import is_finite_number, normalize_intervals, total_interval_ms


def compute_focused_ms(
    start_ms: float,
    paused_intervals: Optional[Iterable[Optional[PauseInterval]]],
    now_ms: float,
) -> int:
    if not is_finite_number(start_ms) or not is_finite_number(now_ms):
        return 0

    end = max(start_ms, now_ms)
    span = end - start_ms
    if span <= 0:
        return 0

    paused = total_interval_ms(normalize_intervals(paused_intervals, start_ms, end))
    focused = span - paused

    if not is_finite_number(focused) or focused <= 0:
        return 0
    # 向下取整：展示值永不超前于真实值。
    return int(min(math.floor(focused), math.floor(span)))


def compute_paused_ms(
    paused_intervals: Optional[Iterable[Optional[PauseInterval]]],
    now_ms: float,
) -> int:
    """当前暂停计时（若有未闭合区间），用于「已暂停 03:12」。"""
    opened: Optional[float] = None
    for iv in paused_intervals or []:
        if iv is None:
            continue
        if getattr(iv, "end_ms", None) is None and is_finite_number(getattr(iv, "start_ms", None)):
            opened = iv.start_ms
    if opened is None or not is_finite_number(now_ms):
        return 0
    return int(max(0, now_ms - opened))


def display_focused_ms(computed_ms: float, max_observed_ms: float) -> int:
    """展示用水位：回拨时数字停在原地，而不是倒退。"""
    return int(max(max(0, computed_ms), max(0, max_observed_ms)))
