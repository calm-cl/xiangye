"""口令派生与主密钥包裹。

层级：口令 --PBKDF2--> KEK --AES-256-GCM 解包--> 主密钥 --FieldCipher--> 字段。

约束：
- 口令错误时 GCM 认证失败，解包抛 UnwrapError；调用方只提示，不重建任何数据。
- 格式：xyk1.<base64url(nonce12 || ciphertext || tag)>，AAD 绑定账号表与列名。
- KDF 参数随账号落库，便于逐账号升级算法/迭代次数。
"""

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

DEFAULT_ALGO = "pbkdf2-sha256"
DEFAULT_ITERATIONS = 600_000
MIN_ITERATIONS = 10_000
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 8
WRAP_PREFIX = "xyk1."

_AAD = b"xy|auth_account|wrapped_key|v1"


class KdfError(Exception):
    """KDF 参数或包裹格式不合法。"""


class UnwrapError(KdfError):
    """口令错误，或包裹数据被篡改。"""


def b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def b64d(text: str) -> bytes:
    if not isinstance(text, str):
        raise KdfError("不是合法的 base64 文本")
    padded = text + "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except Exception as exc:  # noqa: BLE001 - 统一转成 KdfError
        raise KdfError("base64 解码失败") from exc


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def derive_kek(
    password: str,
    salt: bytes,
    iterations: int = DEFAULT_ITERATIONS,
    algo: str = DEFAULT_ALGO,
) -> bytes:
    if algo != DEFAULT_ALGO:
        raise KdfError(f"不支持的 KDF：{algo}")
    if len(salt) < 8:
        raise KdfError("盐长度非法")
    if int(iterations) < MIN_ITERATIONS:
        raise KdfError("KDF 迭代次数过低，拒绝使用")
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, int(iterations), dklen=KEY_BYTES
    )


def wrap_master_key(kek: bytes, master_key: bytes) -> str:
    if len(kek) != KEY_BYTES:
        raise KdfError("KEK 长度非法")
    if len(master_key) != KEY_BYTES:
        raise KdfError("主密钥长度非法")
    nonce = os.urandom(12)
    ciphertext = AESGCM(kek).encrypt(nonce, master_key, _AAD)
    return WRAP_PREFIX + b64e(nonce + ciphertext)


def unwrap_master_key(kek: bytes, token: str) -> bytes:
    if not isinstance(token, str) or not token.startswith(WRAP_PREFIX):
        raise KdfError("主密钥包裹格式不匹配")
    raw = b64d(token[len(WRAP_PREFIX) :])
    if len(raw) <= 12:
        raise KdfError("主密钥包裹长度非法")
    nonce, ciphertext = raw[:12], raw[12:]
    try:
        key = AESGCM(kek).decrypt(nonce, ciphertext, _AAD)
    except (InvalidTag, ValueError) as exc:
        raise UnwrapError("密码错误") from exc
    if len(key) != KEY_BYTES:
        raise KdfError("解包后的主密钥长度非法")
    return key


def validate_new_password(password: str, confirm: str) -> None:
    """只做本地格式校验；不修剪、不改写用户输入。"""
    if password != password.strip():
        raise ValueError("密码首尾不能有空格（中间可以）。")
    if password != confirm:
        raise ValueError("两次输入的密码不一致。")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"密码至少 {MIN_PASSWORD_LENGTH} 位。")
