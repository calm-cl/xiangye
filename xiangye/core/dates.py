"""本地日期工具。全部以 "YYYY-MM-DD" 字符串为载体，用纯日期算术做加减，

避免夏令时/时区偏移导致的「差一天」问题。
"""

import datetime
import re
from typing import Optional

DAY_MS = 86_400_000

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def local_date_of(ms: float, tz_offset_minutes: int) -> str:
    """毫秒 + 时区偏移（分钟，东八区为 +480）→ 本地日期字符串。"""
    shifted = datetime.datetime.fromtimestamp(
        (ms + tz_offset_minutes * 60_000) / 1000, tz=datetime.timezone.utc
    )
    return shifted.strftime("%Y-%m-%d")


def _to_ordinal(date_str: str) -> int:
    return datetime.date.fromisoformat(date_str).toordinal()


def add_days(date_str: str, days: int) -> str:
    return (datetime.date.fromisoformat(date_str) + datetime.timedelta(days=days)).isoformat()


def days_between(from_date: str, to_date: str) -> int:
    """两个日期相差的天数（to - from）。"""
    return _to_ordinal(to_date) - _to_ordinal(from_date)


def week_start_of(date_str: str) -> str:
    """周一为一周起点。"""
    d = datetime.date.fromisoformat(date_str)
    return (d - datetime.timedelta(days=d.weekday())).isoformat()


def week_end_of(date_str: str) -> str:
    return add_days(week_start_of(date_str), 6)


def week_progress(week_start: str, today: str) -> float:
    """周进度（0–1），用于「时间已过多少」类判断。"""
    index = min(6, max(0, days_between(week_start, today)))
    return (index + 1) / 7


def is_date_string(value: str) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
        return True
    except ValueError:
        return False


def local_date_start_ms(date_str: str, tz_offset_minutes: int) -> int:
    """本地日期 00:00 对应的绝对毫秒（用于按周查询）。"""
    epoch = datetime.date(1970, 1, 1)
    days = (datetime.date.fromisoformat(date_str) - epoch).days
    return days * DAY_MS - tz_offset_minutes * 60_000


def parse_local_date(date_str: str) -> Optional[datetime.date]:
    try:
        return datetime.date.fromisoformat(date_str)
    except (ValueError, TypeError):
        return None
