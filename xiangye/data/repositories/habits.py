"""模板 / 习惯 / 打卡 / 储蓄目标的读写。金额与备注列落盘加密。"""

import json
from dataclasses import dataclass, field
from typing import List, Optional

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
class Template:
    id: str
    name: str
    habit_ids: List[str] = field(default_factory=list)
    focus_preset_ms: int = 0
    budget_limit_cents: Optional[int] = None
    is_preset: bool = False
    created_at: int = 0
    updated_at: int = 0
    deleted_at: Optional[int] = None


@dataclass
class Habit:
    id: str
    name: str
    template_id: Optional[str]
    cadence: str
    target_per_week: int
    tag_ids: List[str] = field(default_factory=list)
    remark: Optional[str] = None
    created_at: int = 0
    updated_at: int = 0
    archived_at: Optional[int] = None


@dataclass
class Checkin:
    id: str
    habit_id: str
    local_date: str
    status: str
    source: str
    remark: Optional[str]
    created_at: int
    updated_at: int


@dataclass
class SavingsGoal:
    id: str
    name: str
    target_cents: int
    deadline: Optional[str]
    created_at: int
    updated_at: int = 0
    deleted_at: Optional[int] = None


def create_template(
    db: Database,
    name: str,
    now_ms: int,
    focus_preset_ms: int = 0,
    budget_limit_cents: Optional[int] = None,
    is_preset: bool = False,
) -> Template:
    cipher = _cipher(db)
    template_id = new_id("tp", now_ms)
    db.run(
        "INSERT INTO template (id, name, habit_ids, focus_preset_ms, budget_limit_cents, "
        "is_preset, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        [
            template_id,
            name,
            "[]",
            int(focus_preset_ms),
            cipher.encrypt_int("template", "budget_limit_cents", budget_limit_cents),
            1 if is_preset else 0,
            now_ms,
            now_ms,
        ],
    )
    return get_template(db, template_id)


def get_template(db: Database, template_id: str) -> Optional[Template]:
    row = db.get("SELECT * FROM template WHERE id = ? AND deleted_at IS NULL", [template_id])
    return _map_template(db, row) if row else None


def list_templates(db: Database, include_deleted: bool = False) -> List[Template]:
    sql = "SELECT * FROM template"
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY created_at"
    return [_map_template(db, row) for row in db.all(sql)]


def rename_template(db: Database, template_id: str, name: str, now_ms: int) -> None:
    db.run(
        "UPDATE template SET name = ?, updated_at = ? WHERE id = ?",
        [name.strip(), now_ms, template_id],
    )


def soft_delete_template(db: Database, template_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE template SET deleted_at = ?, updated_at = ? WHERE id = ?",
        [now_ms, now_ms, template_id],
    )


def restore_template(db: Database, template_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE template SET deleted_at = NULL, updated_at = ? WHERE id = ?",
        [now_ms, template_id],
    )


def _map_template(db: Database, row) -> Template:
    return Template(
        id=row["id"],
        name=row["name"],
        habit_ids=_json_list(row["habit_ids"]),
        focus_preset_ms=row["focus_preset_ms"],
        budget_limit_cents=_cipher(db).decrypt_int(
            "template", "budget_limit_cents", row["budget_limit_cents"]
        ),
        is_preset=row["is_preset"] == 1,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
    )


def set_template_habits(db: Database, template_id: str, habit_ids: List[str], now_ms: int) -> None:
    db.run(
        "UPDATE template SET habit_ids = ?, updated_at = ? WHERE id = ?",
        [json.dumps(habit_ids), now_ms, template_id],
    )


def create_habit(
    db: Database,
    name: str,
    now_ms: int,
    template_id: Optional[str] = None,
    cadence: str = "daily",
    target_per_week: int = 7,
) -> Habit:
    habit_id = new_id("hb", now_ms)
    db.run(
        "INSERT INTO habit (id, name, template_id, cadence, target_per_week, tag_ids, "
        "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        [habit_id, name, template_id, cadence, int(target_per_week), "[]", now_ms, now_ms],
    )
    return get_habit(db, habit_id)


def get_habit(db: Database, habit_id: str) -> Optional[Habit]:
    row = db.get("SELECT * FROM habit WHERE id = ? AND deleted_at IS NULL", [habit_id])
    return _map_habit(db, row) if row else None


def list_habits(db: Database, include_archived: bool = False) -> List[Habit]:
    sql = "SELECT * FROM habit WHERE deleted_at IS NULL"
    if not include_archived:
        sql += " AND archived_at IS NULL"
    sql += " ORDER BY created_at"
    return [_map_habit(db, row) for row in db.all(sql)]


def rename_habit(db: Database, habit_id: str, name: str, now_ms: int) -> None:
    db.run(
        "UPDATE habit SET name = ?, updated_at = ? WHERE id = ?",
        [name.strip(), now_ms, habit_id],
    )


def set_habit_archived(db: Database, habit_id: str, archived: bool, now_ms: int) -> None:
    db.run(
        "UPDATE habit SET archived_at = ?, updated_at = ? WHERE id = ?",
        [now_ms if archived else None, now_ms, habit_id],
    )


def _map_habit(db: Database, row) -> Habit:
    return Habit(
        id=row["id"],
        name=row["name"],
        template_id=row["template_id"],
        cadence=row["cadence"],
        target_per_week=row["target_per_week"],
        tag_ids=_json_list(row["tag_ids"]),
        remark=_cipher(db).decrypt_text("habit", "remark", row["remark"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        archived_at=row["archived_at"],
    )


def upsert_checkin(
    db: Database,
    habit_id: str,
    local_date: str,
    now_ms: int,
    status: str = "done",
    source: str = "manual",
    remark: Optional[str] = None,
) -> tuple:
    """唯一索引 (habit_id, local_date) 保证同一天只有一条；返回 (checkin, created)。"""
    cipher = _cipher(db)
    existing = db.get(
        "SELECT * FROM checkin WHERE habit_id = ? AND local_date = ?", [habit_id, local_date]
    )
    remark_ct = cipher.encrypt_text("checkin", "remark", remark)
    if existing:
        db.run(
            "UPDATE checkin SET status = ?, source = ?, remark = ?, updated_at = ?, deleted_at = NULL "
            "WHERE id = ?",
            [status, source, remark_ct, now_ms, existing["id"]],
        )
        return get_checkin(db, existing["id"]), False

    checkin_id = new_id("ck", now_ms)
    db.run(
        "INSERT INTO checkin (id, habit_id, local_date, status, source, tag_ids, remark, "
        "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        [checkin_id, habit_id, local_date, status, source, "[]", remark_ct, now_ms, now_ms],
    )
    return get_checkin(db, checkin_id), True


def get_checkin(db: Database, checkin_id: str) -> Checkin:
    row = db.get("SELECT * FROM checkin WHERE id = ?", [checkin_id])
    return _map_checkin(db, row)


def _map_checkin(db: Database, row) -> Checkin:
    return Checkin(
        id=row["id"],
        habit_id=row["habit_id"],
        local_date=row["local_date"],
        status=row["status"],
        source=row["source"],
        remark=_cipher(db).decrypt_text("checkin", "remark", row["remark"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_checkins(db: Database, from_date: str, to_date: str) -> List[Checkin]:
    rows = db.all(
        "SELECT * FROM checkin WHERE deleted_at IS NULL AND local_date >= ? AND local_date <= ? "
        "ORDER BY local_date",
        [from_date, to_date],
    )
    return [_map_checkin(db, row) for row in rows]


def find_checkin(db: Database, habit_id: str, local_date: str) -> Optional[Checkin]:
    row = db.get(
        "SELECT * FROM checkin WHERE habit_id = ? AND local_date = ? AND deleted_at IS NULL",
        [habit_id, local_date],
    )
    return _map_checkin(db, row) if row else None


def create_savings_goal(
    db: Database, name: str, target_cents: int, now_ms: int, deadline: Optional[str] = None
) -> SavingsGoal:
    cipher = _cipher(db)
    goal_id = new_id("sg", now_ms)
    db.run(
        "INSERT INTO savings_goal (id, name, target_cents, deadline, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?)",
        [
            goal_id,
            cipher.encrypt_text("savings_goal", "name", name),
            cipher.encrypt_int("savings_goal", "target_cents", target_cents),
            deadline,
            now_ms,
            now_ms,
        ],
    )
    return get_savings_goal(db, goal_id)


def get_savings_goal(db: Database, goal_id: str) -> Optional[SavingsGoal]:
    row = db.get("SELECT * FROM savings_goal WHERE id = ? AND deleted_at IS NULL", [goal_id])
    return _map_goal(db, row) if row else None


def list_savings_goals(db: Database, include_deleted: bool = False) -> List[SavingsGoal]:
    sql = "SELECT * FROM savings_goal"
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY created_at"
    return [_map_goal(db, row) for row in db.all(sql)]


def rename_goal(db: Database, goal_id: str, name: str, now_ms: int) -> None:
    db.run(
        "UPDATE savings_goal SET name = ?, updated_at = ? WHERE id = ?",
        [_cipher(db).encrypt_text("savings_goal", "name", name.strip()), now_ms, goal_id],
    )


def soft_delete_goal(db: Database, goal_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE savings_goal SET deleted_at = ?, updated_at = ? WHERE id = ?",
        [now_ms, now_ms, goal_id],
    )


def restore_goal(db: Database, goal_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE savings_goal SET deleted_at = NULL, updated_at = ? WHERE id = ?",
        [now_ms, goal_id],
    )


def _map_goal(db: Database, row) -> SavingsGoal:
    cipher = _cipher(db)
    return SavingsGoal(
        id=row["id"],
        name=cipher.decrypt_text("savings_goal", "name", row["name"]),
        target_cents=cipher.decrypt_int("savings_goal", "target_cents", row["target_cents"]),
        deadline=row["deadline"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
    )
