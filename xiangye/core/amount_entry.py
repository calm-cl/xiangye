"""金额速选与微调（纯函数，便于测试）。金额一律整数分。"""

from typing import Iterable, List, Sequence

from .money import cents_to_yuan, parse_yuan_to_cents


def apply_yuan_delta(text: str, delta_yuan: int) -> str:
    """在当前输入上增减整数元，结果不为负，固定两位小数。非法输入按 0 处理。"""
    cents = parse_yuan_to_cents(text)
    if cents is None:
        cents = 0
    next_cents = max(0, cents + int(delta_yuan) * 100)
    return cents_to_yuan(next_cents)


def recent_amount_cents(
    amounts: Iterable[int],
    exclude_cents: Sequence[int] = (),
    limit: int = 3,
) -> List[int]:
    """按出现顺序去重取最近金额；排除速选里已有的金额。"""
    excluded = set(int(value) for value in exclude_cents)
    seen = set()
    result: List[int] = []
    for value in amounts:
        cents = int(value)
        if cents <= 0 or cents in excluded or cents in seen:
            continue
        seen.add(cents)
        result.append(cents)
        if len(result) >= limit:
            break
    return result
