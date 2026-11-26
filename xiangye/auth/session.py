"""登录态状态机。

状态：setup（首次设置） / signed_out（退出登录） / active（已解锁） /
      locked（手动锁定） / expired（闲置超时）。

进入 locked / expired / signed_out 一律丢弃内存中的主密钥；
重新登录成功后再由 MainWindow 把 Key 交给 FieldCipher。
"""

from enum import Enum
from typing import Optional

from .kdf import KEY_BYTES

DEFAULT_IDLE_TIMEOUT_MS = 15 * 60 * 1000


class AuthState(str, Enum):
    SETUP = "setup"
    SIGNED_OUT = "signed_out"
    ACTIVE = "active"
    LOCKED = "locked"
    EXPIRED = "expired"


class AuthSession:
    def __init__(self, idle_timeout_ms: int = DEFAULT_IDLE_TIMEOUT_MS):
        self.state = AuthState.SETUP
        self.username = ""
        self.idle_timeout_ms = int(idle_timeout_ms)
        self.last_active_ms = 0
        self._key: Optional[bytes] = None

    # ---------- 只读 ----------
    @property
    def key(self) -> Optional[bytes]:
        return self._key

    @property
    def is_active(self) -> bool:
        return self.state is AuthState.ACTIVE

    # ---------- 迁移 ----------
    def require_setup(self) -> None:
        self.state = AuthState.SETUP
        self.username = ""
        self._key = None

    def signed_out(self, username: str = "") -> None:
        self.state = AuthState.SIGNED_OUT
        self.username = username
        self._key = None

    def activate(self, key: bytes, username: str, now_ms: int) -> None:
        if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_BYTES:
            raise ValueError("主密钥长度非法")
        self._key = bytes(key)
        self.username = username
        self.state = AuthState.ACTIVE
        self.last_active_ms = int(now_ms)

    def touch(self, now_ms: int) -> None:
        if self.is_active:
            self.last_active_ms = max(self.last_active_ms, int(now_ms))

    def idle_expired(self, now_ms: int) -> bool:
        if not self.is_active:
            return False
        return int(now_ms) - self.last_active_ms >= self.idle_timeout_ms

    def lock(self, now_ms: int, reason: str = "manual") -> None:
        self._key = None
        self.state = AuthState.EXPIRED if reason == "idle" else AuthState.LOCKED
        self.last_active_ms = int(now_ms)

    def sign_out(self) -> None:
        self._key = None
        self.state = AuthState.SIGNED_OUT
