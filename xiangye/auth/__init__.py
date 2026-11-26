"""登录与本地账号：KDF、密钥包裹、状态机、Provider 抽象。"""

from .errors import AuthError
from .kdf import DEFAULT_ITERATIONS, KEY_BYTES, UnwrapError
from .service import AuthService
from .session import AuthSession, AuthState

__all__ = [
    "AuthError",
    "AuthService",
    "AuthSession",
    "AuthState",
    "DEFAULT_ITERATIONS",
    "KEY_BYTES",
    "UnwrapError",
]
