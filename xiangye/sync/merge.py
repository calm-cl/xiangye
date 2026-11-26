"""按记录 updated_at 合并，冲突不静默覆盖。

判定（针对同一 id 且内容不同）：
- 本地和远端都在上次成功同步之后改过 → 冲突，保留本地，远端记录写入 sync_conflict；
- 时间戳相同但内容不同 → 冲突；
- 仅远端更新 → 覆盖本地；
- 仅本地更新或远端更旧 → 保留本地。

时间戳来自各设备本地时钟，跨设备存在时钟偏差，因此“冲突”可能偏保守：
宁可多提示一次，也不静默丢掉一边的修改。
"""

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..data.db import Database
from .package import SyncError
from .tables import (
    SPECS,
    TABLE_ORDER,
    read_record,
    record_hash,
    validate_record,
    version_of,
    write_record,
)


@dataclass
class Conflict:
    table: str
    record_id: str
    local_updated: int
    remote_updated: int
    remote: dict


@dataclass
class MergeReport:
    inserted: int = 0
    updated: int = 0
    kept_local: int = 0
    conflicts: List[Conflict] = field(default_factory=list)
    skipped_tables: List[str] = field(default_factory=list)


def merge_package(
    db: Database, tables: Dict[str, list], last_sync_ms: int, now_ms: int
) -> MergeReport:
    if db.cipher is None:
        raise SyncError("locked", "数据未解锁，不能合并。")
    report = MergeReport()
    last_sync_ms = int(last_sync_ms or 0)
    with db.transaction():
        for name in TABLE_ORDER:
            rows = tables.get(name)
            if not rows:
                continue
            spec = SPECS[name]
            for record in rows:
                record_id = validate_record(spec, record)
                local = read_record(db, spec, record_id)
                if local is None:
                    write_record(db, spec, record)
                    report.inserted += 1
                    continue
                if spec.append_only:
                    continue
                local_hash = record_hash(local)
                remote_hash = record_hash(record)
                if local_hash == remote_hash:
                    continue
                local_version = version_of(spec, local)
                remote_version = version_of(spec, record)
                local_changed = local_version > last_sync_ms
                remote_changed = remote_version > last_sync_ms
                if local_version == remote_version or (local_changed and remote_changed):
                    _store_conflict(db, spec.name, record_id, local_version, remote_version, record, now_ms)
                    report.conflicts.append(
                        Conflict(spec.name, record_id, local_version, remote_version, record)
                    )
                    continue
                if remote_version > local_version:
                    write_record(db, spec, record)
                    report.updated += 1
                else:
                    report.kept_local += 1
        unknown = [name for name in tables if name not in SPECS]
        report.skipped_tables = unknown
    return report


def _store_conflict(
    db: Database,
    table: str,
    record_id: str,
    local_updated: int,
    remote_updated: int,
    remote: dict,
    now_ms: int,
) -> None:
    cipher = db.cipher
    assert cipher is not None
    payload = json.dumps(remote, ensure_ascii=False)
    token = cipher.encrypt_text("sync_conflict", "remote_json", payload)
    db.run(
        "INSERT INTO sync_conflict (table_name, record_id, remote_json, local_updated, "
        "remote_updated, created_at) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(table_name, record_id) DO UPDATE SET remote_json=excluded.remote_json, "
        "local_updated=excluded.local_updated, remote_updated=excluded.remote_updated, "
        "created_at=excluded.created_at",
        [table, record_id, token, local_updated, remote_updated, now_ms],
    )


def list_conflicts(db: Database) -> List[dict]:
    cipher = db.cipher
    if cipher is None:
        return []
    rows = db.all(
        "SELECT table_name, record_id, local_updated, remote_updated, created_at "
        "FROM sync_conflict ORDER BY created_at DESC"
    )
    return [dict(row) for row in rows]


def conflict_count(db: Database) -> int:
    row = db.get("SELECT COUNT(*) AS n FROM sync_conflict")
    return int(row["n"]) if row else 0


def _load_remote(db: Database, table: str, record_id: str) -> Optional[dict]:
    row = db.get(
        "SELECT remote_json FROM sync_conflict WHERE table_name = ? AND record_id = ?",
        [table, record_id],
    )
    if row is None:
        return None
    cipher = db.cipher
    if cipher is None:
        raise SyncError("locked", "数据未解锁，不能处理冲突。")
    text = cipher.decrypt_text("sync_conflict", "remote_json", row["remote_json"])
    return json.loads(text)


def resolve_conflict(db: Database, table: str, record_id: str, strategy: str) -> None:
    """strategy: remote=采用远端；local=保留本地并清除该冲突。"""
    if table not in SPECS:
        raise SyncError("corrupt", f"未知表：{table}")
    spec = SPECS[table]
    if strategy == "remote":
        remote = _load_remote(db, table, record_id)
        if remote is None:
            raise SyncError("corrupt", "冲突记录已不存在。")
        validate_record(spec, remote)
        with db.transaction():
            write_record(db, spec, remote)
            db.run(
                "DELETE FROM sync_conflict WHERE table_name = ? AND record_id = ?",
                [table, record_id],
            )
        return
    if strategy == "local":
        db.run(
            "DELETE FROM sync_conflict WHERE table_name = ? AND record_id = ?",
            [table, record_id],
        )
        return
    raise SyncError("bad_strategy", "未知的冲突处理方式。")
