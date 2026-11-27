"""纯状态机：输入旧记录与事件，输出新记录；非法转换抛错，不吞掉。

所有副作用（写库、发事件）由调用方在状态转换成功后执行。
"""

import copy
import math
from dataclasses import replace
from typing import Optional

from ..types import FocusSessionRecord, PauseInterval
from .compute_focused_ms import compute_focused_ms


class FocusTransitionError(Exception):
    def __init__(self, from_state: str, event: str):
        super().__init__(f"非法状态转换：{from_state} --{event}-->")
        self.from_state = from_state
        self.event = event


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def create_session(input_data: dict) -> FocusSessionRecord:
    """起一个会话。第一件事就是落库（调用方负责），早于任何动画。"""
    now_ms = input_data["now_ms"]
    return FocusSessionRecord(
        id=input_data["id"],
        state="running",
        start_ms=now_ms,
        start_elapsed_ms=input_data.get("elapsed_ms"),
        paused_intervals=[],
        end_ms=None,
        focused_ms=None,
        last_persisted_at_ms=now_ms,
        max_observed_ms=0,
        clock_anomaly=False,
        target_ms=input_data.get("target_ms"),
        remind_start=bool(input_data.get("remind_start")),
        remind_end=bool(input_data.get("remind_end")),
        template_id=input_data.get("template_id"),
        habit_id=input_data.get("habit_id"),
        tag_ids=list(input_data.get("tag_ids") or []),
        remark=input_data.get("remark"),
        created_at=now_ms,
        updated_at=now_ms,
    )


def _close_open_pause(session: FocusSessionRecord, at_ms: float) -> None:
    for iv in reversed(session.paused_intervals):
        if iv.end_ms is None:
            iv.end_ms = max(iv.start_ms, at_ms)
            return


def _touch_observed(session: FocusSessionRecord, at_ms: float) -> None:
    focused = compute_focused_ms(session.start_ms, session.paused_intervals, at_ms)
    session.max_observed_ms = max(session.max_observed_ms, focused)


def apply_focus_event(session: FocusSessionRecord, event: dict) -> FocusSessionRecord:
    next_session = copy.deepcopy(session)
    at_ms = event.get("at_ms")
    next_session.updated_at = max(
        session.updated_at, at_ms if _finite(at_ms) else next_session.updated_at
    )

    event_type = event["type"]

    if event_type == "PAUSE":
        if next_session.state != "running":
            raise FocusTransitionError(next_session.state, "PAUSE")
        next_session.paused_intervals.append(PauseInterval(event["at_ms"], None))
        next_session.state = "paused"
        next_session.last_persisted_at_ms = event["at_ms"]
        _touch_observed(next_session, event["at_ms"])
        return next_session

    if event_type == "RESUME":
        if next_session.state != "paused":
            raise FocusTransitionError(next_session.state, "RESUME")
        _close_open_pause(next_session, event["at_ms"])
        next_session.state = "running"
        next_session.last_persisted_at_ms = event["at_ms"]
        _touch_observed(next_session, event["at_ms"])
        return next_session

    if event_type == "REQUEST_END":
        if next_session.state not in ("running", "paused"):
            raise FocusTransitionError(next_session.state, "REQUEST_END")
        if next_session.state == "paused":
            _close_open_pause(next_session, event["at_ms"])
        next_session.state = "settling"
        next_session.end_ms = max(next_session.start_ms, event["at_ms"])
        next_session.last_persisted_at_ms = event["at_ms"]
        _touch_observed(next_session, event["at_ms"])
        return next_session

    if event_type == "COMMIT":
        if next_session.state not in ("settling", "pendingReview"):
            raise FocusTransitionError(next_session.state, "COMMIT")
        end_ms = event.get("end_ms")
        focused_ms = event.get("focused_ms")
        if not _finite(end_ms) or end_ms < next_session.start_ms:
            raise ValueError("结束时间非法")
        if not _finite(focused_ms) or focused_ms < 0:
            raise ValueError("专注时长非法")
        next_session.end_ms = int(end_ms)
        next_session.focused_ms = int(focused_ms)
        next_session.clock_anomaly = next_session.clock_anomaly or bool(event.get("clock_anomaly"))
        next_session.state = "committed"
        next_session.last_persisted_at_ms = int(end_ms)
        return next_session

    if event_type == "DISCARD":
        if next_session.state not in ("settling", "pendingReview"):
            raise FocusTransitionError(next_session.state, "DISCARD")
        next_session.state = "discarded"
        next_session.focused_ms = None
        next_session.last_persisted_at_ms = event["at_ms"]
        return next_session

    if event_type == "TOUCH":
        if next_session.state not in ("running", "paused"):
            raise FocusTransitionError(next_session.state, "TOUCH")
        next_session.last_persisted_at_ms = max(
            next_session.last_persisted_at_ms, event["at_ms"]
        )
        _touch_observed(next_session, event["at_ms"])
        return next_session

    if event_type == "RECOVER":
        if next_session.state not in ("running", "paused"):
            raise FocusTransitionError(next_session.state, "RECOVER")
        cut = max(
            next_session.start_ms,
            min(event["now_ms"], next_session.last_persisted_at_ms),
        )
        if next_session.state == "paused":
            # 暂停中被杀：回填未闭合区间，状态保持 paused，净专注不受影响。
            _close_open_pause(next_session, cut)
            next_session.state = "paused"
        else:
            _close_open_pause(next_session, cut)
            next_session.state = "pendingReview"
        next_session.end_ms = int(cut)
        next_session.focused_ms = compute_focused_ms(
            next_session.start_ms, next_session.paused_intervals, cut
        )
        next_session.max_observed_ms = max(
            next_session.max_observed_ms, next_session.focused_ms
        )
        next_session.updated_at = event["now_ms"]
        return next_session

    raise ValueError(f"未知事件 {event_type}")


def with_tags_and_remark(
    session: FocusSessionRecord,
    tag_ids: Optional[list] = None,
    remark: Optional[str] = None,
) -> FocusSessionRecord:
    return replace(
        session,
        tag_ids=list(tag_ids) if tag_ids is not None else session.tag_ids,
        remark=remark if remark is not None else session.remark,
    )
