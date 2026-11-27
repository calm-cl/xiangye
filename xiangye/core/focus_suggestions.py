"""专注建议：按时段、最近历史与习惯做规则化生成，不接外部模型。"""

from dataclasses import dataclass
from typing import List, Optional, Sequence

from .types import FocusSessionRecord


@dataclass(frozen=True)
class FocusSuggestion:
    kind: str          # duration / content / habit
    label: str
    detail: str
    minutes: Optional[int] = None
    habit_id: Optional[str] = None


def _average_focused_minutes(sessions: Sequence[FocusSessionRecord]) -> Optional[int]:
    values = [
        int(session.focused_ms or 0) // 60_000
        for session in sessions
        if session.focused_ms and session.focused_ms > 0
    ]
    if not values:
        return None
    return max(5, sum(values) // len(values))


def build_suggestions(
    now_ms: int,
    tz_offset_minutes: int,
    sessions: Sequence[FocusSessionRecord],
    habits: Sequence[object],
) -> List[FocusSuggestion]:
    """返回 2–3 条短建议；只读输入，不写库。"""
    import datetime

    local = datetime.datetime.fromtimestamp(
        now_ms / 1000, datetime.timezone.utc
    ) + datetime.timedelta(minutes=tz_offset_minutes)
    hour = local.hour
    average = _average_focused_minutes(sessions)

    if 5 <= hour < 11:
        minutes, content = 45, "先做今天最需要思考的那一件，别先回消息。"
    elif 13 <= hour < 16:
        minutes, content = 25, "午后先来一段短的，处理清单里最小的一件。"
    elif 19 <= hour < 23:
        minutes, content = 25, "晚上适合收尾，不开启需要长时间沉浸的新任务。"
    else:
        minutes, content = 30, "选一件边界清楚的事，先做一轮再看要不要继续。"

    if average is not None:
        if average >= 40:
            minutes = max(minutes, 45)
        elif average < 20:
            minutes = min(minutes, 25)

    suggestions = [
        FocusSuggestion(
            "duration",
            f"专注 {minutes} 分钟",
            f"按你最近的平均专注（约 {average} 分钟）和当前时段给出。"
            if average is not None
            else "按当前时段给出的轻量起点，可随时调整。",
            minutes=minutes,
        ),
        FocusSuggestion("content", "先做这一件", content),
    ]

    if habits:
        recent_counts = {}
        for session in sessions:
            if session.habit_id:
                recent_counts[session.habit_id] = recent_counts.get(session.habit_id, 0) + 1
        habit = None
        if recent_counts:
            habit_id = max(recent_counts, key=recent_counts.get)
            habit = next((item for item in habits if item.id == habit_id), None)
        if habit is None:
            habit = max(habits, key=lambda item: getattr(item, "target_per_week", 0))
        if habit is not None:
            suggestions.append(
                FocusSuggestion(
                    "habit",
                    f"接着做：{habit.name}",
                    "来自你最近的专注记录或每周目标，点击直接选中这个习惯。",
                    habit_id=habit.id,
                )
            )
    return suggestions[:3]
