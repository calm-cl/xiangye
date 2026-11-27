"""同步表清单与读写适配：本地密文字段 <-> 包内明文。

规则：
- 只同步业务数据；meta、auth_account、sync_conflict、sync_outbox 不同步。
- [enc] 列在包内是明文（整个包由同步口令加密），写入本地时再用本机主密钥加密。
- 软删行（deleted_at 非空）作为墓碑一起同步，另一台设备据此删除。
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..data.db import Database
from .package import SyncError


@dataclass(frozen=True)
class TableSpec:
    name: str
    columns: tuple
    encrypted: Dict[str, str] = field(default_factory=dict)
    version_column: str = "updated_at"
    append_only: bool = False


SPECS: Dict[str, TableSpec] = {
    "template": TableSpec(
        "template",
        (
            "id", "name", "habit_ids", "focus_preset_ms", "budget_limit_cents",
            "accent", "is_preset", "created_at", "updated_at", "deleted_at",
        ),
        {"budget_limit_cents": "int"},
    ),
    "habit": TableSpec(
        "habit",
        (
            "id", "name", "template_id", "cadence", "target_per_week",
            "default_txn_cents", "default_category_id", "tag_ids", "remark",
            "created_at", "updated_at", "archived_at", "deleted_at",
        ),
        {"default_txn_cents": "int", "remark": "text"},
    ),
    "checkin": TableSpec(
        "checkin",
        (
            "id", "habit_id", "local_date", "status", "source", "tag_ids",
            "remark", "created_at", "updated_at", "deleted_at",
        ),
        {"remark": "text"},
    ),
    "focus_session": TableSpec(
        "focus_session",
        (
            "id", "state", "start_ms", "start_elapsed_ms", "paused_intervals",
            "end_ms", "focused_ms", "last_persisted_at_ms", "max_observed_ms",
            "clock_anomaly", "target_ms", "remind_start", "remind_end",
            "template_id", "habit_id", "tag_ids", "remark",
            "created_at", "updated_at", "deleted_at",
        ),
        {"remark": "text"},
    ),
    "txn": TableSpec(
        "txn",
        (
            "id", "amount_cents", "type", "category_id", "category_name",
            "is_impulse", "impulse_side", "impulse_text", "occurred_at",
            "local_date", "source", "rule_run_id",
            "goal_id", "template_id", "tag_ids", "remark", "created_at",
            "updated_at", "deleted_at",
        ),
        {
            "amount_cents": "int",
            "category_name": "text",
            "remark": "text",
            "impulse_text": "text",
        },
    ),
    "rule": TableSpec(
        "rule",
        (
            "id", "name", "trigger_type", "trigger_ref_id", "action_type",
            "action_payload", "enabled", "created_at", "updated_at", "deleted_at",
        ),
        {"action_payload": "json"},
    ),
    "savings_goal": TableSpec(
        "savings_goal",
        ("id", "name", "target_cents", "deadline", "created_at", "updated_at", "deleted_at"),
        {"name": "text", "target_cents": "int"},
    ),
    "reminder": TableSpec(
        "reminder",
        (
            "id", "kind", "severity", "ref_type", "ref_id", "title", "body",
            "state", "period_key", "due_at", "created_at", "updated_at",
        ),
        {"title": "text", "body": "text"},
    ),
    "inspiration_saved": TableSpec(
        "inspiration_saved",
        (
            "id", "item_id", "title", "url", "source_name", "note", "tag_ids",
            "created_at", "updated_at", "deleted_at",
        ),
        {"note": "text"},
    ),
    "inspiration_task": TableSpec(
        "inspiration_task",
        (
            "id", "saved_id", "item_id", "title", "local_date", "habit_id",
            "template_id", "state", "note", "created_at", "updated_at", "deleted_at",
        ),
        {"note": "text"},
    ),
    "tag": TableSpec(
        "tag",
        ("id", "name", "kind", "builtin", "created_at"),
        version_column="created_at",
        append_only=True,
    ),
    "rule_run": TableSpec(
        "rule_run",
        ("id", "rule_id", "trigger_event_id", "result_type", "result_id", "status", "created_at"),
        version_column="created_at",
        append_only=True,
    ),
    "time_asset_entry": TableSpec(
        "time_asset_entry",
        ("id", "delta_ms", "reason", "ref_id", "balance_after_ms", "created_at"),
        {"delta_ms": "int", "balance_after_ms": "int"},
        version_column="created_at",
        append_only=True,
    ),
}

# 合并顺序：先父后子，避免外键/引用暂时悬空。
TABLE_ORDER = list(SPECS)

MAX_RECORD_BYTES = 2 * 1024 * 1024


def _require_cipher(db: Database):
    if db.cipher is None:
        raise SyncError("locked", "数据未解锁，不能同步。")
    return db.cipher


def record_hash(record: dict) -> str:
    raw = json.dumps(record, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def version_of(spec: TableSpec, record: dict) -> int:
    try:
        return int(record.get(spec.version_column) or 0)
    except (TypeError, ValueError):
        return 0


def decode_row(db: Database, spec: TableSpec, row) -> dict:
    cipher = _require_cipher(db)
    record: dict = {}
    for column in spec.columns:
        value = row[column]
        kind = spec.encrypted.get(column)
        if kind and value is not None:
            if kind == "int":
                value = cipher.decrypt_int(spec.name, column, value)
            elif kind == "json":
                text = cipher.decrypt_text(spec.name, column, value)
                try:
                    value = json.loads(text)
                except (TypeError, ValueError) as exc:
                    raise SyncError(
                        "corrupt", f"本地记录 {spec.name}.{column} 不是合法 JSON。", str(exc)
                    ) from exc
            else:
                value = cipher.decrypt_text(spec.name, column, value)
        record[column] = value
    return record


def encode_row(db: Database, spec: TableSpec, record: dict) -> tuple:
    cipher = _require_cipher(db)
    columns: List[str] = list(spec.columns)
    values: List[object] = []
    for column in columns:
        value = record.get(column)
        kind = spec.encrypted.get(column)
        if kind and value is not None:
            if kind == "int":
                value = cipher.encrypt_int(spec.name, column, value)
            elif kind == "json":
                value = cipher.encrypt_text(spec.name, column, json.dumps(value, ensure_ascii=False))
            else:
                value = cipher.encrypt_text(spec.name, column, value)
        values.append(value)
    return columns, values


def read_record(db: Database, spec: TableSpec, record_id: str) -> Optional[dict]:
    row = db.get(f"SELECT * FROM {spec.name} WHERE id = ?", [record_id])
    return decode_row(db, spec, row) if row else None


def write_record(db: Database, spec: TableSpec, record: dict) -> None:
    columns, values = encode_row(db, spec, record)
    placeholders = ",".join("?" for _ in columns)
    if spec.append_only:
        db.run(
            f"INSERT OR IGNORE INTO {spec.name} ({','.join(columns)}) VALUES ({placeholders})",
            values,
        )
        return
    updates = ",".join(f"{column}=excluded.{column}" for column in columns if column != "id")
    db.run(
        f"INSERT INTO {spec.name} ({','.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT(id) DO UPDATE SET {updates}",
        values,
    )


def snapshot(db: Database) -> Dict[str, List[dict]]:
    """导出全量明文快照（含墓碑），供打包上传。"""
    _require_cipher(db)
    result: Dict[str, List[dict]] = {}
    for name in TABLE_ORDER:
        spec = SPECS[name]
        result[name] = [decode_row(db, spec, row) for row in db.all(f"SELECT * FROM {spec.name}")]
    return result


def validate_record(spec: TableSpec, record: dict) -> str:
    record_id = record.get("id")
    if not isinstance(record_id, str) or not record_id:
        raise SyncError("corrupt", f"{spec.name} 中存在缺少 id 的记录。")
    raw = json.dumps(record, ensure_ascii=False, default=str).encode("utf-8")
    if len(raw) > MAX_RECORD_BYTES:
        raise SyncError("corrupt", f"{spec.name}.{record_id} 记录过大，拒绝合并。")
    return record_id
