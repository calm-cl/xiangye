"""提醒收件箱的「前台扫描」（§8.5.4）。

输入当前状态，输出「此刻应当存在的条目」；不依赖后台调度，重复调用结果稳定。
文案纪律：只陈述事实与后果，不出现「失败 / 又断了 / 坚持住」。
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional

from ..dates import days_between, week_progress, week_start_of
from ..money import format_cents


@dataclass
class ReminderDraft:
    key: str
    kind: str
    severity: str
    ref_type: str
    ref_id: str
    title: str
    body: str
    period_key: str
    state: str = "unread"


@dataclass
class SweepInput:
    today: str
    habits: List[dict] = field(default_factory=list)
    checkins: List[dict] = field(default_factory=list)
    budget: Optional[dict] = None
    focus_goal: Optional[dict] = None


def _js_round(value: float) -> int:
    return int(math.floor(value + 0.5))


def sweep_reminders(data: SweepInput) -> List[ReminderDraft]:
    drafts: List[ReminderDraft] = []
    week_key = week_start_of(data.today)

    for habit in data.habits:
        if habit.get("archived") or habit.get("cadence") != "daily":
            continue

        done_dates = sorted(
            c["local_date"]
            for c in data.checkins
            if c.get("habit_id") == habit["id"]
            and c.get("status") == "done"
            and c["local_date"] <= data.today
        )

        last_done = done_dates[-1] if done_dates else habit.get("created_at_local_date")
        if not last_done:
            continue
        missed = days_between(last_done, data.today) - 1
        if missed < 1:
            continue

        drafts.append(
            ReminderDraft(
                key=f"streak_broken:{habit['id']}:{week_key}",
                kind="streak_broken",
                severity="high" if missed >= 3 else "normal",
                ref_type="habit",
                ref_id=habit["id"],
                title=f"「{habit['name']}」连续 {missed} 天未打卡",
                body="已自动从连续计数中重置，历史记录不受影响。",
                period_key=week_key,
            )
        )

    budget = data.budget
    if budget and budget.get("limit_cents", 0) > 0:
        ratio = budget["spent_cents"] / budget["limit_cents"]
        if ratio >= 0.8:
            percent = _js_round(ratio * 100)
            remaining = max(0, budget["limit_cents"] - budget["spent_cents"])
            drafts.append(
                ReminderDraft(
                    key=f"budget_over:{budget['period_start']}:{data.today}",
                    kind="budget_over",
                    severity="high" if ratio > 1 else "normal",
                    ref_type="budget",
                    ref_id=budget["period_start"],
                    title=f"{budget['label']}预算已用 {percent}%",
                    body=(
                        f"剩余 {format_cents(remaining)}，按当前节奏将在 {budget['period_end']} 触顶。"
                        if remaining > 0
                        else f"已超出 {format_cents(budget['spent_cents'] - budget['limit_cents'])}，后续支出会继续计入。"
                    ),
                    period_key=budget["period_start"],
                )
            )

    focus = data.focus_goal
    if focus and focus.get("goal_ms", 0) > 0:
        progress = focus["focused_ms"] / focus["goal_ms"]
        time_progress = week_progress(focus["week_start"], focus["today"])
        if time_progress - progress > 0.25:
            remaining_min = max(
                0, math.ceil((focus["goal_ms"] - focus["focused_ms"]) / 60_000)
            )
            days_left = max(0, 6 - days_between(focus["week_start"], focus["today"]))
            drafts.append(
                ReminderDraft(
                    key=f"focus_goal_missed:{focus['week_start']}",
                    kind="focus_goal_missed",
                    severity="normal",
                    ref_type="focus",
                    ref_id=focus["week_start"],
                    title=(
                        f"本周专注 {int(focus['focused_ms'] // 60_000)} 分钟 / "
                        f"目标 {int(focus['goal_ms'] // 60_000)} 分钟"
                    ),
                    body=f"还差 {remaining_min} 分钟，剩 {days_left} 天。进度落后于本周已过时间，按自己的节奏来。",
                    period_key=focus["week_start"],
                )
            )

    return drafts


def group_by_severity(items: List[dict]) -> dict:
    """收件箱分组：固定三档，不按时间倒序（§3.4）。"""
    return {
        "actionable": [i for i in items if i.get("severity") == "high"],
        "this_week": [i for i in items if i.get("severity") == "normal"],
        "later": [i for i in items if i.get("severity") == "low"],
    }
