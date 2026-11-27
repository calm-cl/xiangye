"""流水 / 时间资产 / 提醒 / 规则。金额相关列全部密文落盘。"""

import json
from dataclasses import dataclass, field
from typing import List, Optional

from ...core.rules.engine import RuleRecord
from ..db import Database
from ..ids import new_id


def _cipher(db: Database):
    if db.cipher is None:
        raise RuntimeError("数据库未配置字段加密")
    return db.cipher


def _json_list(raw) -> list:
    try:
        parsed = json.loads(raw or "[]")
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


@dataclass
class TxnRecord:
    id: str
    amount_cents: int
    type: str
    category_id: Optional[str]
    category_name: Optional[str]
    is_impulse: bool
    occurred_at: int
    local_date: str
    source: str
    impulse_side: Optional[str] = None
    impulse_text: Optional[str] = None
    rule_run_id: Optional[str] = None
    goal_id: Optional[str] = None
    template_id: Optional[str] = None
    tag_ids: List[str] = field(default_factory=list)
    remark: Optional[str] = None
    created_at: int = 0
    updated_at: int = 0


def insert_txn(db: Database, input_data: dict) -> TxnRecord:
    cipher = _cipher(db)
    now_ms = input_data["now_ms"]
    txn_id = new_id("tx", now_ms)
    db.run(
        "INSERT INTO txn (id, amount_cents, type, category_id, category_name, is_impulse, "
        "impulse_side, impulse_text, occurred_at, local_date, source, rule_run_id, goal_id, "
        "template_id, tag_ids, remark, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            txn_id,
            cipher.encrypt_int("txn", "amount_cents", int(input_data["amount_cents"])),
            input_data["type"],
            input_data.get("category_id"),
            cipher.encrypt_text("txn", "category_name", input_data.get("category_name")),
            1 if input_data.get("is_impulse") else 0,
            input_data.get("impulse_side"),
            cipher.encrypt_text("txn", "impulse_text", input_data.get("impulse_text")),
            input_data.get("occurred_at", now_ms),
            input_data["local_date"],
            input_data.get("source", "manual"),
            input_data.get("rule_run_id"),
            input_data.get("goal_id"),
            input_data.get("template_id"),
            json.dumps(input_data.get("tag_ids") or []),
            cipher.encrypt_text("txn", "remark", input_data.get("remark")),
            now_ms,
            now_ms,
        ],
    )
    return get_txn(db, txn_id)


def _map_txn(db: Database, row) -> TxnRecord:
    cipher = _cipher(db)
    return TxnRecord(
        id=row["id"],
        amount_cents=cipher.decrypt_int("txn", "amount_cents", row["amount_cents"]),
        type=row["type"],
        category_id=row["category_id"],
        category_name=cipher.decrypt_text("txn", "category_name", row["category_name"]),
        is_impulse=row["is_impulse"] == 1,
        impulse_side=row["impulse_side"],
        impulse_text=cipher.decrypt_text("txn", "impulse_text", row["impulse_text"]),
        occurred_at=row["occurred_at"],
        local_date=row["local_date"],
        source=row["source"],
        rule_run_id=row["rule_run_id"],
        goal_id=row["goal_id"],
        template_id=row["template_id"],
        tag_ids=_json_list(row["tag_ids"]),
        remark=cipher.decrypt_text("txn", "remark", row["remark"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def get_txn(db: Database, txn_id: str) -> Optional[TxnRecord]:
    row = db.get("SELECT * FROM txn WHERE id = ? AND deleted_at IS NULL", [txn_id])
    return _map_txn(db, row) if row else None


def list_txns(db: Database, from_date: str, to_date: str) -> List[TxnRecord]:
    rows = db.all(
        "SELECT * FROM txn WHERE deleted_at IS NULL AND local_date >= ? AND local_date <= ? "
        "ORDER BY occurred_at DESC",
        [from_date, to_date],
    )
    return [_map_txn(db, row) for row in rows]


def list_recent_txns(db: Database, limit: int = 5) -> List[TxnRecord]:
    rows = db.all(
        "SELECT * FROM txn WHERE deleted_at IS NULL ORDER BY occurred_at DESC LIMIT ?", [limit]
    )
    return [_map_txn(db, row) for row in rows]


def txns_of_date(db: Database, local_date: str) -> List[TxnRecord]:
    rows = db.all(
        "SELECT * FROM txn WHERE deleted_at IS NULL AND local_date = ? ORDER BY occurred_at DESC",
        [local_date],
    )
    return [_map_txn(db, row) for row in rows]


def soft_delete_txn(db: Database, txn_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE txn SET deleted_at = ?, updated_at = ? WHERE id = ?", [now_ms, now_ms, txn_id]
    )


@dataclass
class TimeAssetEntry:
    id: str
    delta_ms: int
    reason: str
    ref_id: Optional[str]
    balance_after_ms: int
    created_at: int


def time_asset_balance(db: Database) -> int:
    cipher = _cipher(db)
    rows = db.all("SELECT delta_ms FROM time_asset_entry")
    return sum(cipher.decrypt_int("time_asset_entry", "delta_ms", row["delta_ms"]) for row in rows)


def insert_time_asset_entry(
    db: Database, delta_ms: int, reason: str, now_ms: int, ref_id: Optional[str] = None
) -> TimeAssetEntry:
    cipher = _cipher(db)
    entry_id = new_id("ta", now_ms)
    balance = time_asset_balance(db) + int(delta_ms)
    db.run(
        "INSERT INTO time_asset_entry (id, delta_ms, reason, ref_id, balance_after_ms, created_at) "
        "VALUES (?,?,?,?,?,?)",
        [
            entry_id,
            cipher.encrypt_int("time_asset_entry", "delta_ms", int(delta_ms)),
            reason,
            ref_id,
            cipher.encrypt_int("time_asset_entry", "balance_after_ms", balance),
            now_ms,
        ],
    )
    return TimeAssetEntry(entry_id, int(delta_ms), reason, ref_id, balance, now_ms)


def list_time_asset_entries(db: Database) -> List[TimeAssetEntry]:
    cipher = _cipher(db)
    rows = db.all("SELECT * FROM time_asset_entry ORDER BY created_at DESC")
    return [
        TimeAssetEntry(
            id=row["id"],
            delta_ms=cipher.decrypt_int("time_asset_entry", "delta_ms", row["delta_ms"]),
            reason=row["reason"],
            ref_id=row["ref_id"],
            balance_after_ms=cipher.decrypt_int(
                "time_asset_entry", "balance_after_ms", row["balance_after_ms"]
            ),
            created_at=row["created_at"],
        )
        for row in rows
    ]


def savings_total(db: Database, goal_id: Optional[str] = None) -> int:
    cipher = _cipher(db)
    if goal_id is not None:
        rows = db.all(
            "SELECT amount_cents FROM txn WHERE deleted_at IS NULL AND type = 'savings' AND goal_id = ?",
            [goal_id],
        )
    else:
        rows = db.all(
            "SELECT amount_cents FROM txn WHERE deleted_at IS NULL AND type = 'savings'"
        )
    return sum(cipher.decrypt_int("txn", "amount_cents", row["amount_cents"]) for row in rows)


# ---------------- 提醒 ----------------

@dataclass
class ReminderRecord:
    id: str
    kind: str
    severity: str
    ref_type: str
    ref_id: str
    title: str
    body: str
    state: str
    period_key: str
    created_at: int
    updated_at: int


def upsert_reminder(db: Database, draft: dict, now_ms: int) -> bool:
    """幂等：重复扫描只更新文案，不重置已读状态、不产生重复条目。"""
    cipher = _cipher(db)
    existing = db.get(
        "SELECT id FROM reminder WHERE kind = ? AND ref_id = ? AND period_key = ?",
        [draft["kind"], draft["ref_id"], draft["period_key"]],
    )
    title_ct = cipher.encrypt_text("reminder", "title", draft["title"])
    body_ct = cipher.encrypt_text("reminder", "body", draft["body"])
    if existing:
        db.run(
            "UPDATE reminder SET title = ?, body = ?, severity = ?, updated_at = ? WHERE id = ?",
            [title_ct, body_ct, draft["severity"], now_ms, existing["id"]],
        )
        return False
    db.run(
        "INSERT INTO reminder (id, kind, severity, ref_type, ref_id, title, body, state, "
        "period_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,'unread',?,?,?)",
        [
            new_id("rm", now_ms),
            draft["kind"],
            draft["severity"],
            draft["ref_type"],
            draft["ref_id"],
            title_ct,
            body_ct,
            draft["period_key"],
            now_ms,
            now_ms,
        ],
    )
    return True


def list_reminders(db: Database, state: Optional[str] = None) -> List[ReminderRecord]:
    cipher = _cipher(db)
    sql = "SELECT * FROM reminder"
    params: list = []
    if state:
        sql += " WHERE state = ?"
        params.append(state)
    sql += " ORDER BY created_at DESC"
    return [
        ReminderRecord(
            id=row["id"],
            kind=row["kind"],
            severity=row["severity"],
            ref_type=row["ref_type"],
            ref_id=row["ref_id"],
            title=cipher.decrypt_text("reminder", "title", row["title"]),
            body=cipher.decrypt_text("reminder", "body", row["body"]),
            state=row["state"],
            period_key=row["period_key"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in db.all(sql, params)
    ]


def mark_reminder(db: Database, reminder_id: str, state: str, now_ms: int) -> None:
    db.run("UPDATE reminder SET state = ?, updated_at = ? WHERE id = ?", [state, now_ms, reminder_id])


# ---------------- 规则 ----------------

def _map_rule(db: Database, row) -> RuleRecord:
    cipher = _cipher(db)
    raw = cipher.decrypt_text("rule", "action_payload", row["action_payload"])
    try:
        payload = json.loads(raw or "{}")
        payload = payload if isinstance(payload, dict) else {}
    except (TypeError, ValueError):
        payload = {}
    return RuleRecord(
        id=row["id"],
        name=row["name"],
        trigger_type=row["trigger_type"],
        trigger_ref_id=row["trigger_ref_id"],
        action_type=row["action_type"],
        action_payload=payload,
        enabled=row["enabled"] == 1,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
    )


def list_rules(
    db: Database, only_enabled: bool = True, include_deleted: bool = False
) -> List[RuleRecord]:
    sql = "SELECT * FROM rule"
    conditions = []
    if not include_deleted:
        conditions.append("deleted_at IS NULL")
    if only_enabled:
        conditions.append("enabled = 1")
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY created_at"
    return [_map_rule(db, row) for row in db.all(sql)]


def get_rule(db: Database, rule_id: str) -> Optional[RuleRecord]:
    row = db.get("SELECT * FROM rule WHERE id = ? AND deleted_at IS NULL", [rule_id])
    return _map_rule(db, row) if row else None


def create_rule(
    db: Database,
    name: str,
    trigger_type: str,
    trigger_ref_id: Optional[str],
    action_type: str,
    action_payload: dict,
    now_ms: int,
    enabled: bool = True,
) -> RuleRecord:
    cipher = _cipher(db)
    rule_id = new_id("rule", now_ms)
    db.run(
        "INSERT INTO rule (id, name, trigger_type, trigger_ref_id, action_type, action_payload, "
        "enabled, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        [
            rule_id,
            name,
            trigger_type,
            trigger_ref_id,
            action_type,
            cipher.encrypt_text("rule", "action_payload", json.dumps(action_payload, ensure_ascii=False)),
            1 if enabled else 0,
            now_ms,
            now_ms,
        ],
    )
    return get_rule(db, rule_id)


def set_rule_enabled(db: Database, rule_id: str, enabled: bool, now_ms: int) -> None:
    db.run(
        "UPDATE rule SET enabled = ?, updated_at = ? WHERE id = ?",
        [1 if enabled else 0, now_ms, rule_id],
    )


def soft_delete_rule(db: Database, rule_id: str, now_ms: int) -> None:
    """归档规则：停用并写 deleted_at；rule_run 历史不动。"""
    db.run(
        "UPDATE rule SET enabled = 0, deleted_at = ?, updated_at = ? WHERE id = ?",
        [now_ms, now_ms, rule_id],
    )


def restore_rule(db: Database, rule_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE rule SET deleted_at = NULL, updated_at = ? WHERE id = ?",
        [now_ms, rule_id],
    )


def claim_rule_run(
    db: Database, run_id: str, rule_id: str, trigger_event_id: str, result_type: str, now_ms: int
) -> bool:
    """唯一索引 (rule_id, trigger_event_id) 做幂等占位；返回 False 表示已入过账。"""
    cursor = db.run(
        "INSERT INTO rule_run (id, rule_id, trigger_event_id, result_type, result_id, status, created_at) "
        "VALUES (?,?,?,?,NULL,'applied',?) ON CONFLICT(rule_id, trigger_event_id) DO NOTHING",
        [run_id, rule_id, trigger_event_id, result_type, now_ms],
    )
    return cursor.rowcount > 0


def attach_rule_run_result(db: Database, run_id: str, result_id: Optional[str]) -> None:
    db.run("UPDATE rule_run SET result_id = ? WHERE id = ?", [result_id, run_id])


def list_rule_runs(db: Database, trigger_event_id: str) -> List[dict]:
    rows = db.all(
        "SELECT * FROM rule_run WHERE trigger_event_id = ? ORDER BY created_at", [trigger_event_id]
    )
    return [
        {
            "id": row["id"],
            "rule_id": row["rule_id"],
            "result_type": row["result_type"],
            "result_id": row["result_id"],
            "status": row["status"],
        }
        for row in rows
    ]
