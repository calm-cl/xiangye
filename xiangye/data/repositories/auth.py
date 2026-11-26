"""本地账号记录读写（auth_account）。

只存盐、KDF 参数与包裹后的主密钥；任何字段都不含口令或明文主密钥。
"""

from dataclasses import dataclass
from typing import List, Optional

from ..db import Database


@dataclass
class AuthAccount:
    username: str
    provider: str
    kdf_algo: str
    kdf_iter: int
    salt: str
    wrapped_key: str
    failed_count: int
    locked_until: int
    created_at: int
    updated_at: int


def _map(row) -> AuthAccount:
    return AuthAccount(
        username=row["username"],
        provider=row["provider"],
        kdf_algo=row["kdf_algo"],
        kdf_iter=row["kdf_iter"],
        salt=row["salt"],
        wrapped_key=row["wrapped_key"],
        failed_count=row["failed_count"],
        locked_until=row["locked_until"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def get_account(db: Database, username: str) -> Optional[AuthAccount]:
    row = db.get("SELECT * FROM auth_account WHERE username = ?", [username])
    return _map(row) if row else None


def count_accounts(db: Database) -> int:
    row = db.get("SELECT COUNT(*) AS n FROM auth_account")
    return int(row["n"]) if row else 0


def list_usernames(db: Database) -> List[str]:
    return [row["username"] for row in db.all("SELECT username FROM auth_account ORDER BY created_at")]


def create_account(
    db: Database,
    username: str,
    salt: str,
    kdf_iter: int,
    wrapped_key: str,
    now_ms: int,
    provider: str = "local_password",
    kdf_algo: str = "pbkdf2-sha256",
) -> None:
    db.run(
        "INSERT INTO auth_account (username, provider, kdf_algo, kdf_iter, salt, wrapped_key, "
        "failed_count, locked_until, created_at, updated_at) VALUES (?,?,?,?,?,?,0,0,?,?)",
        [username, provider, kdf_algo, kdf_iter, salt, wrapped_key, now_ms, now_ms],
    )


def record_failure(
    db: Database, username: str, now_ms: int, max_attempts: int, base_lock_ms: int, max_lock_ms: int
) -> tuple:
    """累加失败计数；达到阈值后写入 locked_until，返回 (failed_count, locked_until)。"""
    account = get_account(db, username)
    if account is None:
        return 0, 0
    failed = account.failed_count + 1
    locked_until = account.locked_until
    if failed >= max_attempts:
        exponent = min(failed - max_attempts, 6)
        locked_until = now_ms + min(base_lock_ms * (2**exponent), max_lock_ms)
    db.run(
        "UPDATE auth_account SET failed_count = ?, locked_until = ?, updated_at = ? WHERE username = ?",
        [failed, locked_until, now_ms, username],
    )
    return failed, locked_until


def reset_failures(db: Database, username: str, now_ms: int) -> None:
    db.run(
        "UPDATE auth_account SET failed_count = 0, locked_until = 0, updated_at = ? WHERE username = ?",
        [now_ms, username],
    )


def update_secret(
    db: Database,
    username: str,
    salt: str,
    kdf_iter: int,
    wrapped_key: str,
    now_ms: int,
    kdf_algo: str = "pbkdf2-sha256",
) -> None:
    db.run(
        "UPDATE auth_account SET kdf_algo = ?, kdf_iter = ?, salt = ?, wrapped_key = ?, "
        "failed_count = 0, locked_until = 0, updated_at = ? WHERE username = ?",
        [kdf_algo, kdf_iter, salt, wrapped_key, now_ms, username],
    )
