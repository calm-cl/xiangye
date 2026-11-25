"""启动扫描（§5.5）：把上次异常退出的会话收敛到可继续操作的状态。

规则：运行中被杀 → pendingReview（永不自动 commit）；暂停中被杀 → 静默回填未闭合区间。
"""

from dataclasses import dataclass
from typing import Callable, Literal, Optional

from ..types import FocusSessionRecord
from .focus_machine import apply_focus_event

RecoveryAction = Literal["none", "pending_review", "closed_pause"]


@dataclass
class RecoveryResult:
    session: FocusSessionRecord
    action: RecoveryAction
    notice: Optional[str]


def _default_format_time(ms: float) -> str:
    import datetime

    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%H:%M")


def recover_session(
    session: FocusSessionRecord,
    now_ms: float,
    format_time: Optional[Callable[[float], str]] = None,
) -> RecoveryResult:
    if session.state not in ("running", "paused"):
        return RecoveryResult(session=session, action="none", notice=None)

    last_seen = min(now_ms, max(session.start_ms, session.last_persisted_at_ms))
    recovered = apply_focus_event(session, {"type": "RECOVER", "now_ms": now_ms})
    fmt = format_time or _default_format_time

    if session.state == "paused":
        return RecoveryResult(session=recovered, action="closed_pause", notice=None)

    return RecoveryResult(
        session=recovered,
        action="pending_review",
        notice=f"上次计时在 {fmt(last_seen)} 中断，请确认结束时间。",
    )
