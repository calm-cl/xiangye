"""热点缓存、已存灵感与「今天做一件」。

约定：
- 缓存表（source/batch/item）只在本机，不参与同步与导出；过期直接硬删。
- 已存灵感与任务参与同步：note 用 FieldCipher 加密，删除写 deleted_at 作为墓碑。
"""

import json
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from ..db import Database
from ..ids import new_id

MANUAL_SOURCE_NAME = "手动粘贴"
MANUAL_TIER = 3
CACHE_KEEP_DAYS = 7
CACHE_KEEP_MAX = 500
TASK_STATES = ("pending", "done", "skipped")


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
class CachedInspiration:
    id: str
    title: str
    url: str
    source_name: str
    rank: int
    fetched_at: int


@dataclass
class SavedInspiration:
    id: str
    item_id: Optional[str]
    title: str
    url: str
    source_name: str
    note: Optional[str] = None
    tag_ids: List[str] = field(default_factory=list)
    created_at: int = 0
    updated_at: int = 0
    deleted_at: Optional[int] = None


@dataclass
class InspirationTask:
    id: str
    title: str
    local_date: str
    habit_id: Optional[str] = None
    template_id: Optional[str] = None
    state: str = "pending"
    saved_id: Optional[str] = None
    item_id: Optional[str] = None
    note: Optional[str] = None
    created_at: int = 0
    updated_at: int = 0


# ---------- 手动粘贴与缓存 ----------
def cache_manual_items(
    db: Database, entries: List[Tuple[str, str]], now_ms: int
) -> int:
    """写入一批手动条目（title, url），返回实际写入条数。"""
    rows = [(title.strip(), url.strip()) for title, url in entries if title.strip()]
    if not rows:
        return 0
    batch_id = new_id("ib", now_ms)
    db.run(
        "INSERT INTO inspiration_batch (id, source_id, tier, started_at, finished_at, "
        "status, item_count) VALUES (?,?,?,?,?,?,?)",
        [batch_id, None, MANUAL_TIER, now_ms, now_ms, "ok", 0],
    )
    written = 0
    for rank, (title, url) in enumerate(rows, start=1):
        cursor = db.run(
            "INSERT OR IGNORE INTO inspiration_item (id, batch_id, source_id, source_name, "
            "tier, title, url, rank, fetched_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                new_id("ii", now_ms + rank),
                batch_id,
                None,
                MANUAL_SOURCE_NAME,
                MANUAL_TIER,
                title,
                url,
                rank,
                now_ms,
                now_ms,
            ],
        )
        written += cursor.rowcount if cursor.rowcount > 0 else 0
    db.run(
        "UPDATE inspiration_batch SET item_count = ? WHERE id = ?", [written, batch_id]
    )
    prune_cache(db, now_ms)
    return written


def cache_fetched_items(db: Database, items, now_ms: int) -> int:
    """写入内置源抓取结果：替换旧的 tier=1 缓存，保留手动粘贴条目。"""
    rows = []
    seen = set()
    for item in items:
        url = getattr(item, "url", "")
        if url and url in seen:
            continue
        seen.add(url)
        rows.append(item)
        if len(rows) >= 50:
            break
    if not rows:
        return 0
    batch_id = new_id("ib", now_ms)
    with db.transaction():
        db.run("DELETE FROM inspiration_item WHERE tier = 1")
        db.run("DELETE FROM inspiration_batch WHERE tier = 1")
        db.run(
            "INSERT INTO inspiration_batch (id, source_id, tier, started_at, finished_at, "
            "status, item_count) VALUES (?,?,?,?,?,?,?)",
            [batch_id, None, 1, now_ms, now_ms, "ok", len(rows)],
        )
        for rank, item in enumerate(rows, start=1):
            db.run(
                "INSERT INTO inspiration_item (id, batch_id, source_id, source_name, tier, "
                "title, url, rank, fetched_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                [
                    new_id("ii", now_ms + rank),
                    batch_id,
                    getattr(item, "source_id", None),
                    getattr(item, "source_name", ""),
                    1,
                    getattr(item, "title", ""),
                    getattr(item, "url", ""),
                    rank,
                    now_ms,
                    now_ms,
                ],
            )
    prune_cache(db, now_ms)
    return len(rows)


def prune_cache(db: Database, now_ms: int) -> None:
    cutoff = now_ms - CACHE_KEEP_DAYS * 24 * 60 * 60 * 1000
    db.run("DELETE FROM inspiration_item WHERE fetched_at < ?", [cutoff])
    db.run("DELETE FROM inspiration_batch WHERE started_at < ?", [cutoff])
    too_many = db.get("SELECT COUNT(*) AS n FROM inspiration_item")
    overflow = int(too_many["n"] if too_many else 0) - CACHE_KEEP_MAX
    if overflow > 0:
        db.run(
            "DELETE FROM inspiration_item WHERE id IN ("
            "SELECT id FROM inspiration_item ORDER BY fetched_at, rank LIMIT ?)",
            [overflow],
        )


def list_cached_items(db: Database, limit: int = 10) -> List[CachedInspiration]:
    rows = db.all(
        "SELECT id, title, url, source_name, rank, fetched_at FROM inspiration_item "
        "ORDER BY fetched_at DESC, rank, id LIMIT ?",
        [int(limit)],
    )
    return [
        CachedInspiration(
            id=row["id"],
            title=row["title"],
            url=row["url"],
            source_name=row["source_name"],
            rank=row["rank"],
            fetched_at=row["fetched_at"],
        )
        for row in rows
    ]


def cache_summary(db: Database) -> Optional[dict]:
    row = db.get(
        "SELECT COUNT(*) AS n, MAX(fetched_at) AS last_at FROM inspiration_item"
    )
    if not row or not row["n"]:
        return None
    return {"count": int(row["n"]), "last_at": int(row["last_at"] or 0)}


# ---------- 已存灵感 ----------
def find_saved_by_url(db: Database, url: str) -> Optional[SavedInspiration]:
    if not url:
        return None
    row = db.get(
        "SELECT * FROM inspiration_saved WHERE url = ? AND deleted_at IS NULL", [url]
    )
    return _map_saved(db, row) if row else None


def save_inspiration(
    db: Database,
    title: str,
    url: str,
    source_name: str,
    now_ms: int,
    item_id: Optional[str] = None,
    note: Optional[str] = None,
    tag_ids: Optional[List[str]] = None,
) -> Tuple[SavedInspiration, bool]:
    """按 URL 去重；已存在时返回旧记录且 created=False。"""
    existing = find_saved_by_url(db, url)
    if existing is not None:
        return existing, False
    saved_id = new_id("is", now_ms)
    db.run(
        "INSERT INTO inspiration_saved (id, item_id, title, url, source_name, note, "
        "tag_ids, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        [
            saved_id,
            item_id,
            title,
            url,
            source_name,
            _cipher(db).encrypt_text("inspiration_saved", "note", note),
            json.dumps(tag_ids or [], ensure_ascii=False),
            now_ms,
            now_ms,
        ],
    )
    return _map_saved(db, db.get("SELECT * FROM inspiration_saved WHERE id = ?", [saved_id])), True


def list_saved(db: Database, include_deleted: bool = False) -> List[SavedInspiration]:
    sql = "SELECT * FROM inspiration_saved"
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY created_at DESC"
    return [_map_saved(db, row) for row in db.all(sql)]


def update_saved_note(
    db: Database, saved_id: str, note: Optional[str], tag_ids: Optional[List[str]], now_ms: int
) -> None:
    db.run(
        "UPDATE inspiration_saved SET note = ?, tag_ids = ?, updated_at = ? WHERE id = ?",
        [
            _cipher(db).encrypt_text("inspiration_saved", "note", note),
            json.dumps(tag_ids or [], ensure_ascii=False),
            now_ms,
            saved_id,
        ],
    )


def soft_delete_saved(db: Database, saved_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE inspiration_saved SET deleted_at = ?, updated_at = ? WHERE id = ?",
        [now_ms, now_ms, saved_id],
    )


def restore_saved(db: Database, saved_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE inspiration_saved SET deleted_at = NULL, updated_at = ? WHERE id = ?",
        [now_ms, saved_id],
    )


def _map_saved(db: Database, row) -> SavedInspiration:
    return SavedInspiration(
        id=row["id"],
        item_id=row["item_id"],
        title=row["title"],
        url=row["url"],
        source_name=row["source_name"],
        note=_cipher(db).decrypt_text("inspiration_saved", "note", row["note"]),
        tag_ids=_json_list(row["tag_ids"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
    )


# ---------- 今天做一件 ----------
def create_task(
    db: Database,
    title: str,
    local_date: str,
    now_ms: int,
    habit_id: Optional[str] = None,
    template_id: Optional[str] = None,
    saved_id: Optional[str] = None,
    item_id: Optional[str] = None,
    note: Optional[str] = None,
) -> InspirationTask:
    task_id = new_id("it", now_ms)
    db.run(
        "INSERT INTO inspiration_task (id, saved_id, item_id, title, local_date, habit_id, "
        "template_id, state, note, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [
            task_id,
            saved_id,
            item_id,
            title.strip(),
            local_date,
            habit_id,
            template_id,
            "pending",
            _cipher(db).encrypt_text("inspiration_task", "note", note),
            now_ms,
            now_ms,
        ],
    )
    return _map_task(db, db.get("SELECT * FROM inspiration_task WHERE id = ?", [task_id]))


def list_tasks(db: Database, local_date: Optional[str] = None) -> List[InspirationTask]:
    sql = "SELECT * FROM inspiration_task WHERE deleted_at IS NULL"
    params: List[object] = []
    if local_date is not None:
        sql += " AND local_date = ?"
        params.append(local_date)
    sql += " ORDER BY created_at"
    return [_map_task(db, row) for row in db.all(sql, params)]


def set_task_state(db: Database, task_id: str, state: str, now_ms: int) -> None:
    if state not in TASK_STATES:
        raise ValueError(f"未知的任务状态：{state}")
    db.run(
        "UPDATE inspiration_task SET state = ?, updated_at = ? WHERE id = ?",
        [state, now_ms, task_id],
    )


def soft_delete_task(db: Database, task_id: str, now_ms: int) -> None:
    db.run(
        "UPDATE inspiration_task SET deleted_at = ?, updated_at = ? WHERE id = ?",
        [now_ms, now_ms, task_id],
    )


def _map_task(db: Database, row) -> InspirationTask:
    return InspirationTask(
        id=row["id"],
        title=row["title"],
        local_date=row["local_date"],
        habit_id=row["habit_id"],
        template_id=row["template_id"],
        state=row["state"],
        saved_id=row["saved_id"],
        item_id=row["item_id"],
        note=_cipher(db).decrypt_text("inspiration_task", "note", row["note"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
