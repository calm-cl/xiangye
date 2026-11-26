"""本地账号服务：首次设置、登录、改密、旧密钥迁移。

安全约束（对应 docs/auth-design.md）：
- 口令错误时主密钥解不出来，只提示错误；不删除、不重建数据库。
- 已有密文却没有密钥文件时拒绝设置新密码，避免拿新钥匙覆盖旧数据。
- 改密只换 KEK 与盐，主密钥不变，因此旧密文全部照常可解。
"""

import math
import os
import time
from pathlib import Path
from typing import Callable, Optional

from ..data.db import Database
from ..data.keyring import KeyUnavailableError
from ..data.repositories.auth import (
    AuthAccount,
    count_accounts,
    create_account,
    get_account,
    record_failure,
    reset_failures,
    update_secret,
)
from .errors import AuthError
from .kdf import (
    DEFAULT_ITERATIONS,
    KEY_BYTES,
    KdfError,
    UnwrapError,
    b64d,
    b64e,
    derive_kek,
    new_salt,
    unwrap_master_key,
    validate_new_password,
    wrap_master_key,
)

LEGACY_KEY_NAME = "secret.bin"
LEGACY_BACKUP_NAME = "secret.bin.migrated"

MAX_ATTEMPTS = 5
BASE_LOCK_MS = 60_000
MAX_LOCK_MS = 30 * 60_000

META_LAST_USER = "auth_last_user"
META_LEGACY_BACKUP = "auth_legacy_backup"

_ENCRYPTED_COLUMNS = (
    ("template", "budget_limit_cents"),
    ("habit", "default_txn_cents"),
    ("habit", "remark"),
    ("checkin", "remark"),
    ("focus_session", "remark"),
    ("txn", "amount_cents"),
    ("txn", "category_name"),
    ("txn", "remark"),
    ("rule", "action_payload"),
    ("time_asset_entry", "delta_ms"),
    ("savings_goal", "name"),
    ("reminder", "title"),
)


def _lock_message(retry_after_ms: int) -> str:
    seconds = max(1, int(math.ceil(retry_after_ms / 1000)))
    return f"连续失败过多，请在 {seconds} 秒后再试。"


class AuthService:
    def __init__(
        self,
        data_dir: Path,
        db: Database,
        key_provider=None,
        iterations: int = DEFAULT_ITERATIONS,
        now_fn: Optional[Callable[[], int]] = None,
    ):
        self.data_dir = Path(data_dir)
        self.db = db
        self.key_provider = key_provider
        self.iterations = int(iterations)
        self._now = now_fn or (lambda: int(time.time() * 1000))

    # ---------- 状态 ----------
    def state(self) -> str:
        return "setup" if count_accounts(self.db) == 0 else "login"

    def default_username(self) -> str:
        return self.db.get_meta(META_LAST_USER) or "我"

    def account_count(self) -> int:
        return count_accounts(self.db)

    def legacy_key_path(self) -> Path:
        return self.data_dir / LEGACY_KEY_NAME

    def legacy_backup_path(self) -> Optional[Path]:
        name = self.db.get_meta(META_LEGACY_BACKUP)
        if not name:
            candidate = self.data_dir / LEGACY_BACKUP_NAME
            return candidate if candidate.exists() else None
        path = self.data_dir / name
        return path if path.exists() else None

    def remove_legacy_backup(self) -> bool:
        path = self.legacy_backup_path()
        if path is None:
            return False
        try:
            path.unlink()
        except OSError as exc:
            raise AuthError("io_error", f"删除旧密钥备份失败：{exc}") from exc
        self.db.run("DELETE FROM meta WHERE key = ?", [META_LEGACY_BACKUP])
        return True

    # ---------- 首次设置 ----------
    def setup(self, username: str, password: str, confirm: str) -> bytes:
        username = (username or "").strip()
        if not username:
            raise AuthError("invalid_username", "请输入账号名。")
        try:
            validate_new_password(password, confirm)
        except ValueError as exc:
            raise AuthError("weak_password", str(exc)) from exc
        if get_account(self.db, username) is not None:
            raise AuthError("user_exists", "这个账号已存在，请直接登录。")

        master_key = self._master_key_for_setup()
        salt = new_salt()
        kek = derive_kek(password, salt, self.iterations)
        wrapped = wrap_master_key(kek, master_key)

        renamed = self._rename_legacy_key()
        try:
            create_account(
                self.db,
                username=username,
                salt=b64e(salt),
                kdf_iter=self.iterations,
                wrapped_key=wrapped,
                now_ms=self._now(),
            )
        except Exception:
            if renamed is not None:
                try:
                    renamed[1].replace(renamed[0])
                except OSError:
                    pass
            raise

        if renamed is not None:
            self.db.set_meta(META_LEGACY_BACKUP, renamed[1].name)
        self.db.set_meta(META_LAST_USER, username)
        return master_key

    def _master_key_for_setup(self) -> bytes:
        legacy = self.legacy_key_path()
        if legacy.exists():
            if self.key_provider is None:
                raise AuthError(
                    "legacy_key_unavailable",
                    "发现旧密钥文件，但当前环境无法读取。请用原程序启动一次，或恢复数据目录备份。",
                )
            try:
                return self.key_provider.get_key()
            except KeyUnavailableError as exc:
                raise AuthError(
                    "legacy_key_unavailable",
                    f"旧密钥文件无法解开（{exc.code}）。为避免覆盖数据，不会新建主密钥。",
                    detail=exc.detail,
                ) from exc
        if self._has_encrypted_rows():
            raise AuthError(
                "missing_key",
                "发现已有加密数据，但密钥文件缺失。设置密码会新建一把钥匙，旧数据将无法解密；"
                "请先恢复 secret.bin 或数据目录备份。",
            )
        return os.urandom(KEY_BYTES)

    def _has_encrypted_rows(self) -> bool:
        for table, column in _ENCRYPTED_COLUMNS:
            if self.db.get(f"SELECT 1 FROM {table} WHERE {column} IS NOT NULL LIMIT 1"):
                return True
        return False

    def _rename_legacy_key(self):
        legacy = self.legacy_key_path()
        if not legacy.exists():
            return None
        backup = self.data_dir / LEGACY_BACKUP_NAME
        if backup.exists():
            backup = self.data_dir / f"{LEGACY_BACKUP_NAME}-{self._now()}"
        try:
            legacy.replace(backup)
        except OSError as exc:
            raise AuthError("io_error", f"无法改名旧密钥文件：{exc}") from exc
        return legacy, backup

    # ---------- 登录 ----------
    def login(self, username: str, password: str) -> bytes:
        username = (username or "").strip()
        account = get_account(self.db, username)
        if account is None:
            raise AuthError("unknown_user", "找不到这个本地账号，请确认用户名。")
        master_key = self._verify(account, password)
        self.db.set_meta(META_LAST_USER, username)
        return master_key

    def _verify(self, account: AuthAccount, password: str) -> bytes:
        now = self._now()
        if account.locked_until > now:
            raise AuthError(
                "locked",
                _lock_message(account.locked_until - now),
                retry_after_ms=account.locked_until - now,
            )
        try:
            salt = b64d(account.salt)
        except KdfError as exc:
            raise AuthError(
                "corrupt_account",
                "账号记录损坏（盐无法解析）。请从备份恢复数据目录，程序不会重建。",
                detail=str(exc),
            ) from exc
        try:
            kek = derive_kek(password, salt, account.kdf_iter, account.kdf_algo)
            master_key = unwrap_master_key(kek, account.wrapped_key)
        except UnwrapError:
            failed, locked_until = record_failure(
                self.db, account.username, now, MAX_ATTEMPTS, BASE_LOCK_MS, MAX_LOCK_MS
            )
            if locked_until > now:
                raise AuthError(
                    "locked",
                    _lock_message(locked_until - now),
                    retry_after_ms=locked_until - now,
                ) from None
            remaining = max(0, MAX_ATTEMPTS - failed)
            raise AuthError("wrong_password", f"密码错误，还可尝试 {remaining} 次。", remaining=remaining)
        except KdfError as exc:
            raise AuthError(
                "corrupt_account",
                "账号记录损坏（KDF 参数异常）。请从备份恢复数据目录，程序不会重建。",
                detail=str(exc),
            ) from exc

        reset_failures(self.db, account.username, now)
        return master_key

    # ---------- 改密 ----------
    def change_password(self, username: str, current: str, new: str, confirm: str) -> bytes:
        account = get_account(self.db, (username or "").strip())
        if account is None:
            raise AuthError("unknown_user", "找不到这个本地账号。")
        master_key = self._verify(account, current)
        try:
            validate_new_password(new, confirm)
        except ValueError as exc:
            raise AuthError("weak_password", str(exc)) from exc
        salt = new_salt()
        kek = derive_kek(new, salt, self.iterations)
        update_secret(
            self.db,
            account.username,
            salt=b64e(salt),
            kdf_iter=self.iterations,
            wrapped_key=wrap_master_key(kek, master_key),
            now_ms=self._now(),
        )
        return master_key
