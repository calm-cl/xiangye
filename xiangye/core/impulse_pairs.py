"""记账时的成对可选文案：一侧偏向冲动，一侧偏向明智/必要。

原则：中性、不评判、不说教；两侧措辞分量对等；成对出现，可都不选。
"""

from typing import List, Sequence, Tuple

SIDE_IMPULSE = "impulse"
SIDE_CLEAR = "clear"

PAIRS: Tuple[Tuple[str, str], ...] = (
    ("当时很想要，就先记下来", "想过之后，觉得确实需要"),
    ("有一点冲动，但也有理由", "比较过，觉得这笔值得"),
    ("先买了，再慢慢想", "想清楚才买的"),
    ("看到就想要，没来得及多想", "按计划买的，没有超预算"),
    ("情绪上来时下的单", "状态平稳时做的决定"),
    ("买完还有点犹豫", "买完心里比较踏实"),
    ("感觉可能用得上，就先买了", "确定会用，才买的"),
    ("被当时的氛围带着买了", "按自己的节奏选的"),
)


def pick_pairs(offset: int = 0, count: int = 3) -> List[Tuple[str, str]]:
    """按 offset 轮换，返回成对的 count 组；同一组内两侧一一对应。"""
    total = len(PAIRS)
    count = max(1, min(int(count), total))
    start = int(offset) % total
    return [PAIRS[(start + index) % total] for index in range(count)]


def validate_choice(side: str, text: str, pairs: Sequence[Tuple[str, str]]) -> bool:
    """选择必须来自当前展示的成对文案，避免写入过期或伪造的句子。"""
    if side not in (SIDE_IMPULSE, SIDE_CLEAR):
        return False
    column = 0 if side == SIDE_IMPULSE else 1
    return any(pair[column] == text for pair in pairs)
