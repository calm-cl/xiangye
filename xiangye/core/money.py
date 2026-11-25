"""金额与时长格式化。金额内部一律整数分。"""

import math
import re

from .types import Cents

_YUAN_RE = re.compile(r"^\d{1,9}(\.\d{0,2})?$")


def cents_to_yuan(cents: Cents) -> str:
    """分 → 展示字符串，固定两位小数，不带货币符号。"""
    sign = "-" if cents < 0 else ""
    absolute = abs(int(round(cents)))
    yuan = absolute // 100
    fen = absolute % 100
    return f"{sign}{yuan}.{fen:02d}"


def format_cents(cents: Cents) -> str:
    return f"¥{cents_to_yuan(cents)}"


def parse_yuan_to_cents(text: str):
    """用户输入 → 分。只接受最多两位小数的非负数；非法输入返回 None。"""
    cleaned = (text or "").strip()
    if cleaned.startswith("¥"):
        cleaned = cleaned[1:]
    if not _YUAN_RE.match(cleaned):
        return None
    if "." in cleaned:
        whole, frac = cleaned.split(".")
    else:
        whole, frac = cleaned, ""
    cents = int(whole) * 100 + int((frac + "00")[:2])
    return cents


def ms_to_minutes(ms: float) -> int:
    return int(math.floor(max(0, ms) / 60_000))


def format_duration(ms: float) -> str:
    """毫秒 → h:mm:ss / mm:ss 文案。"""
    total = int(max(0, math.floor(ms / 1000)))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def format_hours(ms: float) -> str:
    total_min = int(math.floor(max(0, ms) / 60_000))
    h = total_min // 60
    m = total_min % 60
    return f"{h}h{m:02d}m" if h > 0 else f"{m}m"
