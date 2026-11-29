"""分类使用频次的本地记录（meta 表，JSON；不参与 schema 与同步）。

只影响「子类排序」，不改变任何流水的分类归属。
"""

import json
from typing import Dict

from ..db import Database

META_KEY = "category_usage"


def load_category_usage(db: Database) -> Dict[str, Dict[str, int]]:
    raw = db.get_meta(META_KEY)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    usage: Dict[str, Dict[str, int]] = {}
    for leaf_id, entry in parsed.items():
        if isinstance(entry, dict):
            usage[str(leaf_id)] = {
                "count": int(entry.get("count") or 0),
                "last_used_ms": int(entry.get("last_used_ms") or 0),
            }
    return usage


def record_category_usage(db: Database, leaf_id: str, now_ms: int) -> None:
    usage = load_category_usage(db)
    current = usage.get(leaf_id) or {"count": 0, "last_used_ms": 0}
    usage[leaf_id] = {
        "count": int(current.get("count") or 0) + 1,
        "last_used_ms": int(now_ms),
    }
    db.set_meta(META_KEY, json.dumps(usage, ensure_ascii=False, sort_keys=True))
