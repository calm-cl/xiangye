"""专注会话读写。写进去的永远是时间戳与区间，不做任何累加。"""

import json
from typing import List, Optional

from ...core.timer.compute_focused_ms import compute_focused_ms
from ...core.timer.focus_machine import apply_focus_event
from ...core.timer.settle import plan_settlement
from ...core.types import FocusSessionRecord, PauseInterval
from ..db import Database

_INSERT_SQL = (
    "INSERT INTO focus_session (id, state, start_ms, start_elapsed_ms, paused_intervals, end_ms, "
    "focused_ms, last_persisted_at_ms, max_observed_ms, clock_anomaly, target_ms, remind_start, "
    "remind_end, template_id, habit_id, tag_ids, remark, created_at, updated_at) "
    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)


def _intervals_json(intervals: List[PauseInterval]) -> str:
    return json.dumps([iv.to_dict() for iv in intervals])


def _parse_intervals(raw) -> List[PauseInterval]:
    try:
        parsed = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    out: List[PauseInterval] = []
    for item in parsed:
        if isinstance(item, dict) and isinstance(item.get("start_ms"), (int, float)):
            out.append(PauseInterval(item["start_ms"], item.get("end_ms")))
    return out


def insert_session(db: Database, session: FocusSessionRecord) -> None:
    cipher = db.cipher
    db.run(
        _INSERT_SQL,
        [
            session.id,
            session.state,
            session.start_ms,
            session.start_elapsed_ms,
            _intervals_json(session.paused_intervals),
            session.end_ms,
            session.focused_ms,
            session.last_persisted_at_ms,
            session.max_observed_ms,
            1 if session.clock_anomaly else 0,
            session.target_ms,
            1 if session.remind_start else 0,
            1 if session.remind_end else 0,
            session.template_id,
            session.habit_id,
            json.dumps(session.tag_ids),
            cipher.encrypt_text("focus_session", "remark", session.remark) if cipher and session.remark else None,
            session.created_at,
            session.updated_at,
        ],
    )


def save_session(db: Database, session: FocusSessionRecord) -> None:
    cipher = db.cipher
    db.run(
        "UPDATE focus_session SET state = ?, paused_intervals = ?, end_ms = ?, focused_ms = ?, "
        "last_persisted_at_ms = ?, max_observed_ms = ?, clock_anomaly = ?, target_ms = ?, "
        "remind_start = ?, remind_end = ?, template_id = ?, "
        "habit_id = ?, tag_ids = ?, remark = ?, updated_at = ? WHERE id = ?",
        [
            session.state,
            _intervals_json(session.paused_intervals),
            session.end_ms,
            session.focused_ms,
            session.last_persisted_at_ms,
            session.max_observed_ms,
            1 if session.clock_anomaly else 0,
            session.target_ms,
            1 if session.remind_start else 0,
            1 if session.remind_end else 0,
            session.template_id,
            session.habit_id,
            json.dumps(session.tag_ids),
            cipher.encrypt_text("focus_session", "remark", session.remark) if cipher and session.remark else None,
            session.updated_at,
            session.id,
        ],
    )


def _map_session(db: Database, row) -> FocusSessionRecord:
    cipher = db.cipher
    return FocusSessionRecord(
        id=row["id"],
        state=row["state"],
        start_ms=row["start_ms"],
        start_elapsed_ms=row["start_elapsed_ms"],
        paused_intervals=_parse_intervals(row["paused_intervals"]),
        end_ms=row["end_ms"],
        focused_ms=row["focused_ms"],
        last_persisted_at_ms=row["last_persisted_at_ms"],
        max_observed_ms=row["max_observed_ms"],
        clock_anomaly=row["clock_anomaly"] == 1,
        target_ms=row["target_ms"],
        remind_start=row["remind_start"] == 1,
        remind_end=row["remind_end"] == 1,
        template_id=row["template_id"],
        habit_id=row["habit_id"],
        tag_ids=json.loads(row["tag_ids"] or "[]"),
        remark=cipher.decrypt_text("focus_session", "remark", row["remark"]) if cipher and row["remark"] else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def get_session(db: Database, session_id: str) -> Optional[FocusSessionRecord]:
    row = db.get("SELECT * FROM focus_session WHERE id = ?", [session_id])
    return _map_session(db, row) if row else None


def get_active_session(db: Database) -> Optional[FocusSessionRecord]:
    row = db.get(
        "SELECT * FROM focus_session WHERE state IN ('running','paused','settling','pendingReview') "
        "AND deleted_at IS NULL ORDER BY start_ms DESC LIMIT 1"
    )
    return _map_session(db, row) if row else None


def list_sessions(db: Database, from_ms: int, to_ms: int) -> List[FocusSessionRecord]:
    rows = db.all(
        "SELECT * FROM focus_session WHERE state = 'committed' AND start_ms >= ? AND start_ms < ? "
        "AND deleted_at IS NULL ORDER BY start_ms DESC",
        [from_ms, to_ms],
    )
    return [_map_session(db, row) for row in rows]


def preview_focused_ms(session: FocusSessionRecord, now_ms: int) -> int:
    """回前台/窗口激活时的重算：只读，不写库，可每帧调用。"""
    return int(
        max(
            0,
            max(
                compute_focused_ms(session.start_ms, session.paused_intervals, now_ms),
                session.max_observed_ms,
            ),
        )
    )


def apply_session_event(db: Database, session: FocusSessionRecord, event: dict) -> FocusSessionRecord:
    nxt = apply_focus_event(session, event)
    save_session(db, nxt)
    return nxt


__all__ = [
    "insert_session",
    "save_session",
    "get_session",
    "get_active_session",
    "list_sessions",
    "preview_focused_ms",
    "apply_session_event",
    "plan_settlement",
]
