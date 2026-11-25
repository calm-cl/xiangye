"""把暂停区间归一化为「干净、互不重叠、按序」的闭区间。

顺序固定：裁剪到窗口 → 丢弃非法与零长 → 排序 → 归并（相邻即合并）。
裁剪必须先于归并，否则复用的旧区间可能算到会话开始之前，导致负时长。
"""

import math
from dataclasses import dataclass
from typing import Iterable, List, Optional

from ..types import PauseInterval


@dataclass
class ClosedInterval:
    start_ms: float
    end_ms: float


def is_finite_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def normalize_intervals(
    intervals: Optional[Iterable[Optional[PauseInterval]]],
    window_start_ms: float,
    window_end_ms: float,
) -> List[ClosedInterval]:
    lo = min(window_start_ms, window_end_ms)
    hi = max(window_start_ms, window_end_ms)
    result: List[ClosedInterval] = []

    for raw in intervals or []:
        if raw is None:
            continue
        start = getattr(raw, "start_ms", None)
        raw_end = getattr(raw, "end_ms", None)
        # 未闭合区间视为「暂停到窗口末尾」：宁可少算专注，不多算。
        end = hi if raw_end is None else raw_end
        if not is_finite_number(start) or not is_finite_number(end):
            continue

        s = min(max(start, lo), hi)
        e = min(max(end, lo), hi)
        if e > s:
            result.append(ClosedInterval(s, e))

    result.sort(key=lambda iv: (iv.start_ms, iv.end_ms))

    merged: List[ClosedInterval] = []
    for iv in result:
        last = merged[-1] if merged else None
        # 相邻（i.start <= last.end）也合并：连续两次暂停等价于一次长暂停。
        if last is not None and iv.start_ms <= last.end_ms:
            if iv.end_ms > last.end_ms:
                last.end_ms = iv.end_ms
        else:
            merged.append(ClosedInterval(iv.start_ms, iv.end_ms))
    return merged


def total_interval_ms(intervals: Iterable[ClosedInterval]) -> float:
    return sum(iv.end_ms - iv.start_ms for iv in intervals)
