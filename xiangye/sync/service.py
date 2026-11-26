"""同步服务：拉取 → 验签解密 → 合并 → 全量重新打包 → 原子上传。

关键约束：
- 包内数据只由同步口令保护；本机登录口令与同步口令相互独立，
  因此两台设备可以用不同登录密码，只要同步口令相同即可互通。
- 口令错误、包损坏、版本不兼容时在合并之前失败，本地与远端都不改动。
- 冲突不覆盖本地，写入 sync_conflict 供界面裁决。
"""

import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..data.db import Database
from ..data.schema_sql import SCHEMA_VERSION
from .merge import MergeReport, conflict_count, merge_package
from .package import SyncError, create_package, read_package
from .tables import snapshot
from .targets import SyncTarget, build_target

META_CONFIG = "sync_config_enc"
META_PASS = "sync_pass_enc"
META_LAST_AT = "sync_last_at"
META_LAST_RESULT = "sync_last_result"
META_DEVICE = "sync_device_id"

Progress = Optional[Callable[[str, int, int], None]]
Cancelled = Optional[Callable[[], bool]]


@dataclass
class SyncConfig:
    kind: str = "local"
    path: str = ""
    filename: str = "xiangye-sync.bin"
    url: str = ""
    username: str = ""
    password: str = ""
    endpoint: str = ""
    bucket: str = ""
    object_key: str = "xiangye-sync.bin"
    region: str = "us-east-1"
    access_key: str = ""
    secret_key: str = ""
    auto_minutes: int = 0

    def options(self) -> dict:
        return {
            "path": self.path,
            "filename": self.filename,
            "url": self.url,
            "username": self.username,
            "password": self.password,
            "endpoint": self.endpoint,
            "bucket": self.bucket,
            "object_key": self.object_key,
            "region": self.region,
            "access_key": self.access_key,
            "secret_key": self.secret_key,
        }

    def describe(self) -> str:
        if self.kind == "local":
            return f"本地文件夹：{self.path}"
        if self.kind == "webdav":
            return f"WebDAV：{self.url}"
        if self.kind == "s3":
            return f"S3：{self.bucket}/{self.object_key}"
        return self.kind


@dataclass
class SyncResult:
    uploaded_bytes: int
    downloaded_bytes: int
    merge: MergeReport = field(default_factory=MergeReport)
    conflicts: int = 0
    created_at: int = 0

    @property
    def summary(self) -> str:
        return (
            f"上传 {self.uploaded_bytes} B · 下载 {self.downloaded_bytes} B · "
            f"新增 {self.merge.inserted} / 更新 {self.merge.updated} / "
            f"冲突 {len(self.merge.conflicts)}"
        )


class SyncService:
    def __init__(self, db: Database, now_fn: Optional[Callable[[], int]] = None):
        self.db = db
        self._now = now_fn or (lambda: int(time.time() * 1000))

    # ---------- 配置 ----------
    def _cipher(self):
        if self.db.cipher is None:
            raise SyncError("locked", "数据未解锁，不能读写同步配置。")
        return self.db.cipher

    def configured(self) -> bool:
        return bool(self.db.get_meta(META_CONFIG))

    def load_config(self) -> Optional[SyncConfig]:
        token = self.db.get_meta(META_CONFIG)
        if not token:
            return None
        cipher = self._cipher()
        try:
            raw = cipher.decrypt_text("meta", "sync_config", token)
            data = json.loads(raw)
        except Exception as exc:  # noqa: BLE001 - 配置损坏要明确报错
            raise SyncError("corrupt", "同步配置无法解密，请重新填写。", str(exc)) from exc
        return SyncConfig(**{key: data[key] for key in data if key in SyncConfig.__dataclass_fields__})

    def save_config(self, config: SyncConfig, passphrase: Optional[str], remember: bool) -> None:
        cipher = self._cipher()
        raw = json.dumps(config.__dict__, ensure_ascii=False)
        token = cipher.encrypt_text("meta", "sync_config", raw)
        self.db.set_meta(META_CONFIG, token)
        if passphrase and remember:
            self.db.set_meta(
                META_PASS, cipher.encrypt_text("meta", "sync_pass", passphrase)
            )
        elif not remember:
            self.db.run("DELETE FROM meta WHERE key = ?", [META_PASS])

    def saved_passphrase(self) -> Optional[str]:
        token = self.db.get_meta(META_PASS)
        if not token:
            return None
        return self._cipher().decrypt_text("meta", "sync_pass", token)

    def has_saved_passphrase(self) -> bool:
        return bool(self.db.get_meta(META_PASS))

    def last_sync_at(self) -> int:
        raw = self.db.get_meta(META_LAST_AT)
        try:
            return int(raw or 0)
        except ValueError:
            return 0

    def last_result(self) -> str:
        return self.db.get_meta(META_LAST_RESULT) or "尚未同步"

    def build_target(self, config: SyncConfig) -> SyncTarget:
        return build_target(config.kind, config.options())

    def _device_id(self) -> str:
        value = self.db.get_meta(META_DEVICE)
        if not value:
            value = os.urandom(8).hex()
            self.db.set_meta(META_DEVICE, value)
        return value

    # ---------- 同步 ----------
    def sync(
        self,
        passphrase: Optional[str] = None,
        progress: Progress = None,
        cancelled: Cancelled = None,
    ) -> SyncResult:
        self._cipher()
        config = self.load_config()
        if config is None:
            raise SyncError("not_configured", "还没有配置同步目标。")
        phrase = passphrase or self.saved_passphrase()
        if not phrase:
            raise SyncError("no_passphrase", "请输入同步口令。")

        target = self.build_target(config)
        last_at = self.last_sync_at()
        now = self._now()

        downloaded = target.download(progress, cancelled)
        report = MergeReport()
        if downloaded:
            package = read_package(downloaded, phrase)
            report = merge_package(self.db, package.tables, last_at, now)

        if cancelled is not None and cancelled():
            raise SyncError("cancelled", "同步已取消；本地已合并的数据会保留。")

        payload = create_package(
            snapshot(self.db), phrase, now, device=self._device_id(), schema=SCHEMA_VERSION
        )
        target.upload(payload, progress, cancelled)

        result = SyncResult(
            uploaded_bytes=len(payload),
            downloaded_bytes=len(downloaded or b""),
            merge=report,
            conflicts=conflict_count(self.db),
            created_at=now,
        )
        self.db.set_meta(META_LAST_AT, str(now))
        self.db.set_meta(META_LAST_RESULT, f"{_format_ms(now)} · {result.summary}")
        return result

    def record_failure(self, error: SyncError) -> None:
        self.db.set_meta(META_LAST_RESULT, f"{_format_ms(self._now())} · 失败：{error.message}")


def _format_ms(ms: int) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ms / 1000))
    except (OSError, ValueError):
        return str(ms)
