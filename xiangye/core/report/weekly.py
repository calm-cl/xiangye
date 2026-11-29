"""周报（Q2 未定：不接 LLM，只用规则化文案，保证可复现、离线可用）。

聚合与文案都是纯函数；数据层只负责取数。
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional

from ..categories import top_or_other
from ..dates import add_days, days_between, week_start_of
from ..money import format_cents

DAY_LABELS = ["一", "二", "三", "四", "五", "六", "日"]


@dataclass
class WeekMetrics:
    focused_ms: int = 0
    daily_focused_ms: List[int] = field(default_factory=lambda: [0] * 7)
    peak_day_index: int = 0
    low_day_index: int = 0
    checkin_done: int = 0
    checkin_expected: int = 0
    checkin_rate: float = 0.0
    spend_cents: int = 0
    impulse_count: int = 0
    impulse_cents: int = 0
    savings_cents: int = 0
    categories: List[dict] = field(default_factory=list)
    budget_used_ratio: Optional[float] = None
    sample_days: int = 0


@dataclass
class WeeklyReport:
    metrics: WeekMetrics
    narrative: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)


def _js_round(value: float) -> int:
    return int(math.floor(value + 0.5))


def aggregate_week(input_data: dict) -> WeekMetrics:
    week_start = input_data["week_start"]
    daily = [0] * 7
    focused_ms = 0
    active_days = set()

    for session in input_data.get("sessions") or []:
        index = days_between(week_start, session["local_date"])
        if index < 0 or index > 6:
            continue
        value = max(0, session.get("focused_ms") or 0)
        daily[index] += value
        focused_ms += value
        if value > 0:
            active_days.add(session["local_date"])

    checkin_done = 0
    for checkin in input_data.get("checkins") or []:
        index = days_between(week_start, checkin["local_date"])
        if 0 <= index <= 6 and checkin.get("status") == "done":
            checkin_done += 1

    checkin_expected = 0
    for habit in input_data.get("habit_targets") or []:
        raw = 7 if habit.get("cadence") == "daily" else habit.get("target_per_week", 0)
        checkin_expected += max(0, min(7, raw))
    checkin_rate = min(1, checkin_done / checkin_expected) if checkin_expected > 0 else 0.0

    spend_cents = 0
    impulse_count = 0
    impulse_cents = 0
    savings_cents = 0
    by_category: dict = {}

    for txn in input_data.get("transactions") or []:
        index = days_between(week_start, txn["local_date"])
        if index < 0 or index > 6:
            continue
        amount = txn.get("amount_cents") or 0
        if txn.get("type") == "expense":
            spend_cents += amount
            if txn.get("is_impulse"):
                impulse_count += 1
                impulse_cents += amount
            # 周报按大类聚合：food.snack → 食品；老 id / 未知 id 归「其他」。
            key, name = top_or_other(txn.get("category_id"))
            if key in by_category:
                by_category[key]["cents"] += amount
            else:
                by_category[key] = {
                    "category_id": key,
                    "category_name": name,
                    "cents": amount,
                    "share": 0.0,
                }
        elif txn.get("type") == "savings":
            savings_cents += amount

    categories = []
    for slice_ in by_category.values():
        share = _js_round((slice_["cents"] / spend_cents) * 1000) / 1000 if spend_cents > 0 else 0.0
        categories.append({**slice_, "share": share})
    categories.sort(key=lambda item: -item["cents"])

    peak = 0
    low = 0
    for index, value in enumerate(daily):
        if value > daily[peak]:
            peak = index
        if value < daily[low]:
            low = index

    budget_limit = input_data.get("budget_limit_cents")
    return WeekMetrics(
        focused_ms=focused_ms,
        daily_focused_ms=daily,
        peak_day_index=peak,
        low_day_index=low,
        checkin_done=checkin_done,
        checkin_expected=checkin_expected,
        checkin_rate=checkin_rate,
        spend_cents=spend_cents,
        impulse_count=impulse_count,
        impulse_cents=impulse_cents,
        savings_cents=savings_cents,
        categories=categories,
        budget_used_ratio=(
            _js_round((spend_cents / budget_limit) * 100) / 100
            if budget_limit and budget_limit > 0
            else None
        ),
        sample_days=len(active_days),
    )


def _hours_text(ms: float) -> str:
    total_min = int(math.floor(max(0, ms) / 60_000))
    h = total_min // 60
    m = total_min % 60
    return f"{h}h{m:02d}m" if h > 0 else f"{m}m"


def build_weekly_report(input_data: dict) -> WeeklyReport:
    metrics = aggregate_week(input_data)
    narrative: List[str] = []
    suggestions: List[str] = []

    if metrics.focused_ms > 0:
        narrative.append(
            f"这周净专注 {_hours_text(metrics.focused_ms)}，"
            f"最多的一天是周{DAY_LABELS[metrics.peak_day_index]}。"
        )
    else:
        narrative.append("这周还没有专注记录。没有关系，下周挑一个 20 分钟的开始就好。")

    if metrics.checkin_expected > 0:
        narrative.append(
            f"打卡 {metrics.checkin_done} / {metrics.checkin_expected}，"
            f"打卡率 {_js_round(metrics.checkin_rate * 100)}%。"
        )

    if metrics.spend_cents > 0:
        top = metrics.categories[0] if metrics.categories else None
        top_text = (
            f"，最多的是{top['category_name']}（{format_cents(top['cents'])}）" if top else ""
        )
        narrative.append(f"支出 {format_cents(metrics.spend_cents)}{top_text}。")

    if metrics.impulse_count > 0 and metrics.sample_days >= 3:
        narrative.append(
            f"冲动消费 {metrics.impulse_count} 次、{format_cents(metrics.impulse_cents)}，"
            f"占本周支出的 {_js_round(metrics.impulse_cents / max(1, metrics.spend_cents) * 100)}%。"
        )
    elif metrics.impulse_count > 0:
        narrative.append(f"冲动消费 {metrics.impulse_count} 次。样本还太少，下周再看关联。")

    if metrics.savings_cents > 0:
        narrative.append(f"按规则自动存入目标储蓄 {format_cents(metrics.savings_cents)}。")

    weakest_day = metrics.daily_focused_ms[metrics.low_day_index]
    if weakest_day < 15 * 60_000 and metrics.focused_ms > 0:
        suggestions.append(
            f"周{DAY_LABELS[metrics.low_day_index]}只有 {_hours_text(weakest_day)}，可考虑那天不排任务。"
        )
    if metrics.checkin_rate < 0.7 and metrics.checkin_expected > 0:
        suggestions.append("把最想保留的 1 个习惯固定在某个时间点，其余先放下。")
    if metrics.impulse_count >= 2:
        suggestions.append("冲动消费前给自己 10 分钟，再决定要不要记这一笔。")
    if metrics.budget_used_ratio is not None and metrics.budget_used_ratio > 0.9:
        suggestions.append("预算接近上限，可以把剩下的额度拆成「本周还能花多少」。")

    fillers = ["把下周的一次专注安排在上午。", "挑一个习惯，连续做 3 天就够。", "周日记一笔当日复盘，不用长。"]
    while len(suggestions) < 3:
        suggestions.append(fillers[len(suggestions)])

    return WeeklyReport(metrics=metrics, narrative=narrative, suggestions=suggestions[:3])


def week_range_of(week_start: str) -> dict:
    normalized = week_start_of(week_start)
    return {"start": normalized, "end": add_days(normalized, 6)}
