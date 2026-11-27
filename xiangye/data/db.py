"""SQLite 连接与迁移。

- 单连接、单进程；WAL 便于崩溃后恢复。
- 迁移只升不降：库版本高于程序版本时直接报错，不尝试改写。
- 事务统一 BEGIN IMMEDIATE，避免延迟锁升级。
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, List, Optional

from .schema_sql import SCHEMA_SQL, SCHEMA_VERSION


class Database:
    def __init__(self, path: str, cipher=None):
        self.path = path
        self.cipher = cipher
        self.conn = sqlite3.connect(path, timeout=10.0, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA synchronous = NORMAL")

    # ---------- 原生查询 ----------
    def run(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, tuple(params))

    def all(self, sql: str, params: Iterable[Any] = ()) -> List[sqlite3.Row]:
        return list(self.conn.execute(sql, tuple(params)).fetchall())

    def get(self, sql: str, params: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        return self.conn.execute(sql, tuple(params)).fetchone()

    @contextmanager
    def transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    # ---------- 迁移 ----------
    def migrate(self) -> None:
        current = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if current > SCHEMA_VERSION:
            raise RuntimeError(
                f"数据库版本 {current} 高于程序支持的 {SCHEMA_VERSION}，请升级程序后再打开"
            )
        self.conn.executescript(SCHEMA_SQL)
        self._ensure_v5_columns()
        if current < SCHEMA_VERSION:
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self.conn.commit()

    def _ensure_column(self, table: str, column: str, declaration: str) -> None:
        columns = {
            row[1] for row in self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in columns:
            self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")

    def _ensure_v5_columns(self) -> None:
        """v5：记账成对标签、专注目标与提醒。只加列，不改旧数据。"""
        self._ensure_column("txn", "impulse_side", "TEXT")
        self._ensure_column("txn", "impulse_text", "TEXT")
        self._ensure_column("focus_session", "target_ms", "INTEGER")
        self._ensure_column("focus_session", "remind_start", "INTEGER")
        self._ensure_column("focus_session", "remind_end", "INTEGER")

    # ---------- meta ----------
    def get_meta(self, key: str) -> Optional[str]:
        row = self.get("SELECT value FROM meta WHERE key = ?", [key])
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.run(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            [key, value],
        )

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001 - 关闭失败不应阻塞退出
            pass


def open_database(path: Path, cipher=None) -> Database:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = Database(str(path), cipher=cipher)
    try:
        db.migrate()
    except Exception:
        # 迁移失败只关闭连接，不删除、不重建原库。
        db.close()
        raise
    return db
