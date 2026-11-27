"""全局基础类型。时间一律毫秒整数（Ms），金额一律分（Cents）。"""

from dataclasses import dataclass, field
from typing import List, Literal, Optional

Ms = int
Cents = int

FocusState = Literal["running", "paused", "settling", "pendingReview", "committed", "discarded"]
TransactionType = Literal["expense", "income", "zero", "savings"]
ReminderSeverity = Literal["high", "normal", "low"]
ReminderKind = Literal["streak_broken", "budget_over", "focus_goal_missed", "milestone"]
ReminderState = Literal["unread", "read", "done"]


@dataclass
class PauseInterval:
    """暂停区间；end_ms 为 None 表示「仍在暂停中」（未闭合）。"""

    start_ms: float
    end_ms: Optional[float] = None

    def to_dict(self) -> dict:
        return {"start_ms": self.start_ms, "end_ms": self.end_ms}

    @staticmethod
    def from_dict(raw: dict) -> "PauseInterval":
        return PauseInterval(raw.get("start_ms"), raw.get("end_ms"))


@dataclass
class FocusSessionRecord:
    """专注会话记录（§4.3）。"""

    id: str
    state: FocusState
    start_ms: int
    start_elapsed_ms: Optional[int]
    paused_intervals: List[PauseInterval] = field(default_factory=list)
    end_ms: Optional[int] = None
    focused_ms: Optional[int] = None
    last_persisted_at_ms: int = 0
    max_observed_ms: int = 0
    clock_anomaly: bool = False
    target_ms: Optional[int] = None
    remind_start: bool = False
    remind_end: bool = False
    template_id: Optional[str] = None
    habit_id: Optional[str] = None
    tag_ids: List[str] = field(default_factory=list)
    remark: Optional[str] = None
    created_at: int = 0
    updated_at: int = 0
