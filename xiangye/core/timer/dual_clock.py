"""双时钟判定（§8.5.3，桌面端沿用同名语义）。

挂钟可被用户或自动对时改动；单调时钟（Python 的 time.monotonic）不受影响，
但进程重启后归零。两者对照即可区分「正常 / 用户改时间 / 重启 / 无法判定」。

纯函数：只吃两个增量，不读系统时钟，便于单测。
"""

import math
from dataclasses import dataclass
from typing import Literal, Optional

DualClockVerdict = Literal["normal", "clock_changed", "reboot", "uncertain"]

DEFAULT_TOLERANCE_MS = 2_000
DEFAULT_UNCERTAIN_MS = 24 * 3_600_000


@dataclass
class DualClockResult:
    verdict: DualClockVerdict
    effective_delta_ms: int
    clock_anomaly: bool
    reason: str


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def evaluate_dual_clock(
    input_data: dict,
    tolerance_ms: Optional[int] = None,
    uncertain_threshold_ms: Optional[int] = None,
) -> DualClockResult:
    tolerance = DEFAULT_TOLERANCE_MS if tolerance_ms is None else tolerance_ms
    uncertain_at = DEFAULT_UNCERTAIN_MS if uncertain_threshold_ms is None else uncertain_threshold_ms
    wall = input_data.get("wall_delta_ms")
    elapsed = input_data.get("elapsed_delta_ms")

    if not _finite(wall) or not _finite(elapsed):
        return DualClockResult(
            verdict="uncertain",
            effective_delta_ms=int(max(0, wall if _finite(wall) else 0)),
            clock_anomaly=True,
            reason="时间增量不可用",
        )

    if input_data.get("reboot_detected") or elapsed < 0:
        return DualClockResult(
            verdict="reboot",
            effective_delta_ms=int(max(0, wall)),
            clock_anomaly=True,
            reason="检测到进程/系统重启，改以挂钟为准，需用户确认结束时间",
        )

    diff = wall - elapsed

    if abs(diff) <= tolerance:
        return DualClockResult(
            verdict="normal",
            effective_delta_ms=int(max(0, wall)),
            clock_anomaly=False,
            reason="双时钟一致",
        )

    if abs(diff) > uncertain_at:
        return DualClockResult(
            verdict="uncertain",
            # 保守取较小值，避免把不存在的时间算成专注。
            effective_delta_ms=int(max(0, min(wall, elapsed))),
            clock_anomaly=True,
            reason="双时钟差异过大，需用户确认",
        )

    # 中等偏差：以较小值为准（宁可少算），并标记异常。
    return DualClockResult(
        verdict="clock_changed",
        effective_delta_ms=int(max(0, min(wall, elapsed))),
        clock_anomaly=True,
        reason=(
            "挂钟被向前调整，已改用单调时钟"
            if diff > 0
            else "挂钟被向后调整，已改用单调时钟"
        ),
    )
