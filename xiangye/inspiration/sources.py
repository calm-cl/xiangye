"""内置源的数据库读写与刷新间隔。"""

import json
from dataclasses import dataclass
from typing import List, Optional

from ..data.db import Database
from .builtin import BUILTINS, source_by_id
from .fetch import Source

META_INTERVAL = "inspiration_auto_minutes"
DEFAULT_INTERVAL_MINUTES = 30


@dataclass
class SourceConfig:
    id: str
    name: str
    kind: str
    parser: str
    url: str
    enabled: bool
    builtin: bool
    description: str = ""
    last_error: Optional[str] = None
    last_ok_at: Optional[int] = None


def ensure_builtin_sources(db: Database, now_ms: int) -> None:
    """补齐内置源；已存在的行保留用户开关，只更新名称/地址/解析器。"""
    for order, builtin in enumerate(BUILTINS):
        options = json.dumps({"parser": builtin.parser}, ensure_ascii=False)
        row = db.get("SELECT id FROM inspiration_source WHERE id = ?", [builtin.id])
        if row:
            db.run(
                "UPDATE inspiration_source SET tier = 1, kind = ?, name = ?, url = ?, "
                "builtin = 1, sort_order = ?, options_json = ?, updated_at = ? WHERE id = ?",
                [
                    builtin.kind,
                    builtin.name,
                    builtin.url,
                    order,
                    options,
                    now_ms,
                    builtin.id,
                ],
            )
        else:
            db.run(
                "INSERT INTO inspiration_source (id, tier, kind, name, url, builtin, "
                "enabled, sort_order, options_json, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [
                    builtin.id,
                    1,
                    builtin.kind,
                    builtin.name,
                    builtin.url,
                    1,
                    int(builtin.default_enabled),
                    order,
                    options,
                    now_ms,
                    now_ms,
                ],
            )


def _parser_of(options_json: str) -> str:
    try:
        data = json.loads(options_json or "{}")
        parser = data.get("parser")
        return parser if isinstance(parser, str) else "rss"
    except (TypeError, ValueError):
        return "rss"


def list_source_configs(db: Database) -> List[SourceConfig]:
    rows = db.all(
        "SELECT * FROM inspiration_source WHERE builtin = 1 AND deleted_at IS NULL "
        "ORDER BY sort_order, id"
    )
    configs = []
    for row in rows:
        builtin = source_by_id(row["id"])
        configs.append(
            SourceConfig(
                id=row["id"],
                name=row["name"],
                kind=row["kind"],
                parser=_parser_of(row["options_json"]),
                url=row["url"] or "",
                enabled=bool(row["enabled"]),
                builtin=bool(row["builtin"]),
                description=builtin.description if builtin else "",
                last_error=row["last_error"],
                last_ok_at=row["last_ok_at"],
            )
        )
    return configs


def enabled_sources(db: Database) -> List[Source]:
    return [
        Source(config.id, config.name, config.parser, config.url)
        for config in list_source_configs(db)
        if config.enabled and config.url
    ]


def set_source_enabled(db: Database, source_id: str, enabled: bool, now_ms: int) -> None:
    db.run(
        "UPDATE inspiration_source SET enabled = ?, updated_at = ? WHERE id = ?",
        [int(enabled), now_ms, source_id],
    )


def load_interval(db: Database) -> int:
    raw = db.get_meta(META_INTERVAL)
    if raw is None:
        return DEFAULT_INTERVAL_MINUTES
    try:
        minutes = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_MINUTES
    return max(0, min(1440, minutes))


def save_interval(db: Database, minutes: int) -> None:
    db.set_meta(META_INTERVAL, str(max(0, min(1440, int(minutes)))))


def record_source_result(
    db: Database, source_id: str, error_code: Optional[str], now_ms: int
) -> None:
    if error_code:
        db.run(
            "UPDATE inspiration_source SET last_error = ?, last_error_at = ?, "
            "updated_at = ? WHERE id = ?",
            [error_code, now_ms, now_ms, source_id],
        )
    else:
        db.run(
            "UPDATE inspiration_source SET last_error = NULL, last_ok_at = ?, "
            "updated_at = ? WHERE id = ?",
            [now_ms, now_ms, source_id],
        )
