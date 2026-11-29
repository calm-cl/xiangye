"""内置记账分类树（v5 的纯增量，不改 schema）。

大类 → 子类，子类 id 形如 ``food.snack``。分类树是内置词表：不提供新增、重命名或删除，
避免历史流水里的引用悬空；老流水的 ``category_id`` / ``category_name`` 原样保留，不做批量改写。
"""

from typing import Dict, List, Optional, Tuple

# (大类 id, 展示名)
TOP_CATEGORIES: List[Tuple[str, str]] = [
    ("food", "食品"),
    ("transport", "出行"),
    ("study", "学习"),
    ("daily", "日用"),
    ("fun", "娱乐"),
    ("other", "其他"),
]

# 大类 id → [(子类 id, 展示名), ...]
LEAVES: Dict[str, List[Tuple[str, str]]] = {
    "food": [
        ("food.meal", "正餐"),
        ("food.snack", "零食"),
        ("food.drink", "饮品"),
        ("food.fruit", "水果"),
    ],
    "transport": [
        ("transport.metro", "公交地铁"),
        ("transport.taxi", "打车"),
        ("transport.fuel", "加油"),
        ("transport.parking", "停车"),
    ],
    "study": [
        ("study.book", "书"),
        ("study.course", "课程"),
        ("study.stationery", "文具"),
        ("study.exam", "考试"),
    ],
    "daily": [
        ("daily.market", "超市"),
        ("daily.clean", "清洁"),
        ("daily.home", "家居"),
        ("daily.care", "个护"),
    ],
    "fun": [
        ("fun.movie", "电影"),
        ("fun.game", "游戏"),
        ("fun.party", "聚会"),
        ("fun.member", "会员"),
    ],
    "other": [
        ("other.gift", "礼物"),
        ("other.medical", "医疗"),
        ("other.misc", "杂项"),
    ],
}

TOP_NAMES = dict(TOP_CATEGORIES)
LEAF_NAMES = {leaf_id: name for leaves in LEAVES.values() for leaf_id, name in leaves}

QUICK_YUAN = (10, 20, 30, 50, 100)


def top_category(category_id: Optional[str]) -> Optional[Tuple[str, str]]:
    """按 id 前缀映射到 (大类 id, 大类名)；映射不到返回 None（老 id、空值、未知值）。"""
    if not category_id:
        return None
    text = str(category_id)
    top_id = text.split(".", 1)[0]
    if top_id not in LEAVES:
        return None
    # 允许直接写大类 id；子类 id 也按前缀归类。
    if text != top_id and text not in LEAF_NAMES:
        return None
    return top_id, TOP_NAMES[top_id]


def top_or_other(category_id: Optional[str]) -> Tuple[str, str]:
    """周报口径：映射不到的支出归入「其他」，不丢失金额。"""
    return top_category(category_id) or ("other", TOP_NAMES["other"])


def sort_leaves(top_id: str, usage: Optional[dict] = None) -> List[Tuple[str, str]]:
    """子类排序：最近用过的置顶 → 使用次数降序 → 内置顺序。"""
    usage = usage or {}
    leaves = list(LEAVES.get(top_id, []))

    def sort_key(item: Tuple[str, str]) -> tuple:
        leaf_id = item[0]
        entry = usage.get(leaf_id) or {}
        return (
            -int(entry.get("last_used_ms") or 0),
            -int(entry.get("count") or 0),
            leaves.index(item),
        )

    return sorted(leaves, key=sort_key)
