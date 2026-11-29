"""导出包：CSV + JSON 全量、离线生成、无任何权限/付费判断。

代码里根本没有「是否会员」的分支——这是最可靠的承诺方式。
包内是明文（字段加密只保护落盘），因此 meta.json 会明确提示妥善保管。
"""

import datetime
import io
import json
import zipfile
from typing import Dict

from ...core.categories import top_category
from ...core.money import cents_to_yuan
from ..db import Database
from ..repositories.habits import list_checkins, list_habits, list_savings_goals, list_templates
from ..repositories.ledger import list_reminders, list_rules, list_time_asset_entries, list_txns
from ..repositories.sessions import _parse_intervals  # noqa: PLC2701 - 同包内部工具
from .csv import generic_csv, to_csv, with_bom

SCHEMA_VERSION = 1


def _iso(ms):
    if ms is None:
        return ""
    return datetime.datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def build_export_bundle(db: Database, now_ms: int, app_version: str = "0.1.0") -> dict:
    cipher = db.cipher

    txn_rows = db.all("SELECT * FROM txn ORDER BY occurred_at DESC")
    transactions = [
        {
            "id": row["id"],
            "local_date": row["local_date"],
            "occurred_at": row["occurred_at"],
            "occurred_at_iso": _iso(row["occurred_at"]),
            "amount_cents": cipher.decrypt_int("txn", "amount_cents", row["amount_cents"]),
            "type": row["type"],
            "category_id": row["category_id"],
            "category_name": cipher.decrypt_text("txn", "category_name", row["category_name"]),
            "category_top_id": (
                top_category(row["category_id"])[0] if top_category(row["category_id"]) else None
            ),
            "category_top_name": (
                top_category(row["category_id"])[1] if top_category(row["category_id"]) else None
            ),
            "is_impulse": row["is_impulse"],
            "impulse_side": row["impulse_side"],
            "impulse_text": cipher.decrypt_text("txn", "impulse_text", row["impulse_text"]),
            "source": row["source"],
            "rule_run_id": row["rule_run_id"],
            "goal_id": row["goal_id"],
            "template_id": row["template_id"],
            "tag_ids": row["tag_ids"],
            "remark": cipher.decrypt_text("txn", "remark", row["remark"]),
            "deleted_at": row["deleted_at"],
        }
        for row in txn_rows
    ]

    session_rows = db.all("SELECT * FROM focus_session ORDER BY start_ms DESC")
    sessions = [
        {
            "id": row["id"],
            "state": row["state"],
            "start_ms": row["start_ms"],
            "start_iso": _iso(row["start_ms"]),
            "end_ms": row["end_ms"],
            "end_iso": _iso(row["end_ms"]),
            "focused_ms": row["focused_ms"],
            "paused_intervals": row["paused_intervals"],
            "clock_anomaly": row["clock_anomaly"],
            "habit_id": row["habit_id"],
            "template_id": row["template_id"],
            "tag_ids": row["tag_ids"],
            "remark": cipher.decrypt_text("focus_session", "remark", row["remark"]),
        }
        for row in session_rows
    ]

    checkins = [
        {
            "id": c.id,
            "habit_id": c.habit_id,
            "local_date": c.local_date,
            "status": c.status,
            "source": c.source,
            "remark": c.remark,
        }
        for c in list_checkins(db, "0000-01-01", "9999-12-31")
    ]
    ledger = [
        {
            "id": e.id,
            "delta_ms": e.delta_ms,
            "delta_minutes": e.delta_ms // 60_000,
            "reason": e.reason,
            "ref_id": e.ref_id,
            "balance_after_ms": e.balance_after_ms,
            "created_at": e.created_at,
            "created_at_iso": _iso(e.created_at),
        }
        for e in list_time_asset_entries(db)
    ]
    rules = [
        {
            "id": r.id,
            "name": r.name,
            "trigger_type": r.trigger_type,
            "trigger_ref_id": r.trigger_ref_id,
            "action_type": r.action_type,
            "action_payload": r.action_payload,
            "enabled": r.enabled,
        }
        for r in list_rules(db, only_enabled=False)
    ]
    runs = [
        {
            "id": row["id"],
            "rule_id": row["rule_id"],
            "trigger_event_id": row["trigger_event_id"],
            "result_type": row["result_type"],
            "result_id": row["result_id"],
            "status": row["status"],
            "created_at": row["created_at"],
        }
        for row in db.all("SELECT * FROM rule_run ORDER BY created_at")
    ]
    goals = [
        {
            "id": g.id,
            "name": g.name,
            "target_cents": g.target_cents,
            "deadline": g.deadline,
            "created_at": g.created_at,
        }
        for g in list_savings_goals(db)
    ]
    reminders = [
        {
            "id": r.id,
            "kind": r.kind,
            "severity": r.severity,
            "ref_type": r.ref_type,
            "ref_id": r.ref_id,
            "title": r.title,
            "body": r.body,
            "state": r.state,
            "period_key": r.period_key,
            "created_at": r.created_at,
        }
        for r in list_reminders(db)
    ]
    habits = [
        {
            "id": h.id,
            "name": h.name,
            "template_id": h.template_id,
            "cadence": h.cadence,
            "target_per_week": h.target_per_week,
            "archived_at": h.archived_at,
        }
        for h in list_habits(db, include_archived=True)
    ]
    templates = [
        {
            "id": t.id,
            "name": t.name,
            "habit_ids": t.habit_ids,
            "focus_preset_ms": t.focus_preset_ms,
            "budget_limit_cents": t.budget_limit_cents,
            "is_preset": t.is_preset,
        }
        for t in list_templates(db)
    ]
    saved_inspirations = [
        {
            "id": row["id"],
            "item_id": row["item_id"],
            "title": row["title"],
            "url": row["url"],
            "source_name": row["source_name"],
            "note": cipher.decrypt_text("inspiration_saved", "note", row["note"]),
            "tag_ids": row["tag_ids"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "deleted_at": row["deleted_at"],
        }
        for row in db.all(
            "SELECT * FROM inspiration_saved WHERE deleted_at IS NULL ORDER BY created_at DESC"
        )
    ]
    inspiration_tasks = [
        {
            "id": row["id"],
            "saved_id": row["saved_id"],
            "item_id": row["item_id"],
            "title": row["title"],
            "local_date": row["local_date"],
            "habit_id": row["habit_id"],
            "template_id": row["template_id"],
            "state": row["state"],
            "note": cipher.decrypt_text("inspiration_task", "note", row["note"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "deleted_at": row["deleted_at"],
        }
        for row in db.all(
            "SELECT * FROM inspiration_task WHERE deleted_at IS NULL ORDER BY created_at"
        )
    ]

    transactions_csv = to_csv(
        [
            [
                t["id"],
                t["local_date"],
                t["occurred_at"],
                t["occurred_at_iso"],
                t["amount_cents"],
                cents_to_yuan(t["amount_cents"]),
                t["type"],
                t["category_id"],
                t["category_name"],
                t["category_top_id"],
                t["category_top_name"],
                t["is_impulse"],
                t["impulse_side"],
                t["impulse_text"],
                t["source"],
                t["rule_run_id"],
                t["goal_id"],
                t["template_id"],
                t["tag_ids"],
                t["remark"],
                t["deleted_at"],
            ]
            for t in transactions
        ],
        [
            "id",
            "local_date",
            "occurred_at",
            "occurred_at_iso",
            "amount_cents",
            "amount_display",
            "type",
            "category_id",
            "category_name",
            "category_top_id",
            "category_top_name",
            "is_impulse",
            "impulse_side",
            "impulse_text",
            "source",
            "rule_run_id",
            "goal_id",
            "template_id",
            "tag_ids",
            "remark",
            "deleted_at",
        ],
    )

    sessions_csv = to_csv(
        [
            [
                s["id"],
                s["state"],
                s["start_ms"],
                s["start_iso"],
                s["end_ms"],
                s["end_iso"],
                s["focused_ms"],
                "" if s["focused_ms"] is None else s["focused_ms"] // 60_000,
                s["paused_intervals"],
                s["clock_anomaly"],
                s["habit_id"],
                s["template_id"],
                s["tag_ids"],
                s["remark"],
            ]
            for s in sessions
        ],
        [
            "id",
            "state",
            "start_ms",
            "start_iso",
            "end_ms",
            "end_iso",
            "focused_ms",
            "focused_minutes",
            "paused_intervals",
            "clock_anomaly",
            "habit_id",
            "template_id",
            "tag_ids",
            "remark",
        ],
    )

    files: Dict[str, str] = {
        "transactions.csv": with_bom(transactions_csv),
        "focus_sessions.csv": with_bom(sessions_csv),
        "checkins.csv": with_bom(
            generic_csv(
                ["id", "habit_id", "local_date", "status", "source", "remark"],
                [
                    [c["id"], c["habit_id"], c["local_date"], c["status"], c["source"], c["remark"]]
                    for c in checkins
                ],
            )
        ),
        "time_asset_ledger.csv": with_bom(
            generic_csv(
                ["id", "delta_ms", "delta_minutes", "reason", "ref_id", "balance_after_ms", "created_at"],
                [
                    [
                        e["id"],
                        e["delta_ms"],
                        e["delta_minutes"],
                        e["reason"],
                        e["ref_id"],
                        e["balance_after_ms"],
                        e["created_at"],
                    ]
                    for e in ledger
                ],
            )
        ),
        "rules.csv": with_bom(
            generic_csv(
                [
                    "id",
                    "name",
                    "trigger_type",
                    "trigger_ref_id",
                    "action_type",
                    "action_payload",
                    "enabled",
                ],
                [
                    [
                        r["id"],
                        r["name"],
                        r["trigger_type"],
                        r["trigger_ref_id"],
                        r["action_type"],
                        json.dumps(r["action_payload"], ensure_ascii=False),
                        r["enabled"],
                    ]
                    for r in rules
                ],
            )
        ),
        "rule_runs.csv": with_bom(
            generic_csv(
                ["id", "rule_id", "trigger_event_id", "result_type", "result_id", "status", "created_at"],
                [
                    [
                        r["id"],
                        r["rule_id"],
                        r["trigger_event_id"],
                        r["result_type"],
                        r["result_id"],
                        r["status"],
                        r["created_at"],
                    ]
                    for r in runs
                ],
            )
        ),
        "savings_goals.csv": with_bom(
            generic_csv(
                ["id", "name", "target_cents", "target_display", "deadline", "created_at"],
                [
                    [g["id"], g["name"], g["target_cents"], cents_to_yuan(g["target_cents"]), g["deadline"], g["created_at"]]
                    for g in goals
                ],
            )
        ),
        "reminders.csv": with_bom(
            generic_csv(
                ["id", "kind", "severity", "ref_type", "ref_id", "title", "body", "state", "period_key", "created_at"],
                [
                    [
                        r["id"],
                        r["kind"],
                        r["severity"],
                        r["ref_type"],
                        r["ref_id"],
                        r["title"],
                        r["body"],
                        r["state"],
                        r["period_key"],
                        r["created_at"],
                    ]
                    for r in reminders
                ],
            )
        ),
        "habits.csv": with_bom(
            generic_csv(
                ["id", "name", "template_id", "cadence", "target_per_week", "archived_at"],
                [
                    [h["id"], h["name"], h["template_id"], h["cadence"], h["target_per_week"], h["archived_at"]]
                    for h in habits
                ],
            )
        ),
        "templates.csv": with_bom(
            generic_csv(
                ["id", "name", "habit_ids", "focus_preset_ms", "budget_limit_cents", "is_preset"],
                [
                    [
                        t["id"],
                        t["name"],
                        json.dumps(t["habit_ids"]),
                        t["focus_preset_ms"],
                        t["budget_limit_cents"],
                        t["is_preset"],
                    ]
                    for t in templates
                ],
            )
        ),
        "inspirations_saved.csv": with_bom(
            generic_csv(
                ["id", "title", "url", "source_name", "note", "tag_ids", "created_at"],
                [
                    [
                        s["id"],
                        s["title"],
                        s["url"],
                        s["source_name"],
                        s["note"],
                        s["tag_ids"],
                        s["created_at"],
                    ]
                    for s in saved_inspirations
                ],
            )
        ),
        "inspiration_tasks.csv": with_bom(
            generic_csv(
                [
                    "id",
                    "title",
                    "local_date",
                    "habit_id",
                    "template_id",
                    "state",
                    "note",
                    "created_at",
                ],
                [
                    [
                        t["id"],
                        t["title"],
                        t["local_date"],
                        t["habit_id"],
                        t["template_id"],
                        t["state"],
                        t["note"],
                        t["created_at"],
                    ]
                    for t in inspiration_tasks
                ],
            )
        ),
    }

    counts = {
        "transactions": len(transactions),
        "focus_sessions": len(sessions),
        "checkins": len(checkins),
        "time_asset_ledger": len(ledger),
        "rules": len(rules),
        "rule_runs": len(runs),
        "savings_goals": len(goals),
        "reminders": len(reminders),
        "habits": len(habits),
        "templates": len(templates),
        "inspirations_saved": len(saved_inspirations),
        "inspiration_tasks": len(inspiration_tasks),
    }

    files["meta.json"] = json.dumps(
        {
            "app": "xiangye-desktop",
            "schema_version": SCHEMA_VERSION,
            "app_version": app_version,
            "exported_at": _iso(now_ms),
            "exported_at_ms": now_ms,
            "counts": counts,
            "note": "本包为明文导出，请妥善保管。金额同时提供 amount_cents（整数分）与 amount_display（两位小数）。",
        },
        ensure_ascii=False,
        indent=2,
    )

    files["full.json"] = json.dumps(
        {
            "schema_version": SCHEMA_VERSION,
            "transactions": transactions,
            "sessions": sessions,
            "checkins": checkins,
            "ledger": ledger,
            "rules": rules,
            "rule_runs": runs,
            "goals": goals,
            "reminders": reminders,
            "habits": habits,
            "templates": templates,
            "inspirations_saved": saved_inspirations,
            "inspiration_tasks": inspiration_tasks,
        },
        ensure_ascii=False,
        indent=2,
    )

    stamp = datetime.datetime.fromtimestamp(now_ms / 1000).strftime("%Y%m%d-%H%M")
    return {
        "file_name": f"xiangye-export-{stamp}.zip",
        "files": files,
        "zip_bytes": zip_bytes(files),
        "counts": counts,
    }


def zip_bytes(files: Dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text.encode("utf-8"))
    return buffer.getvalue()


__all__ = ["build_export_bundle", "zip_bytes", "_parse_intervals"]
