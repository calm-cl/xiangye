"""字段级加密（AES-256-GCM）。

为什么不是 SQLCipher：Windows 上 pysqlcipher3 需要编译 OpenSSL/SQLCipher，
本机没有构建链；字段级加密用 cryptography（已安装）即可落地，而且能单测。

约束：
- 每条密文独立随机 nonce（12 字节），AAD 绑定 表名|列名|版本，防止密文被搬到别的列。
- 解密失败必须抛 CryptoError，绝不返回 0 或空串——宁可不显示，也不静默改数。
- 格式：v1.<base64url(nonce || ciphertext || tag)>
"""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_PREFIX = "v1."
_NONCE_BYTES = 12


class CryptoError(Exception):
    """密文不可读（密钥不对/数据被改/格式损坏）。"""


def _aad(table: str, column: str) -> bytes:
    return f"xy|{table}|{column}|v1".encode("utf-8")


class FieldCipher:
    def __init__(self, key: bytes):
        if len(key) not in (16, 24, 32):
            raise ValueError("密钥长度必须是 16/24/32 字节")
        self._aead = AESGCM(key)

    def encrypt_text(self, table: str, column: str, plaintext) -> str:
        if plaintext is None:
            return None
        nonce = os.urandom(_NONCE_BYTES)
        ct = self._aead.encrypt(nonce, str(plaintext).encode("utf-8"), _aad(table, column))
        return _PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")

    def decrypt_text(self, table: str, column: str, token) -> str:
        if token is None:
            return None
        if not isinstance(token, str) or not token.startswith(_PREFIX):
            raise CryptoError(f"{table}.{column} 不是可识别的密文")
        payload = token[len(_PREFIX) :]
        payload += "=" * (-len(payload) % 4)
        try:
            raw = base64.urlsafe_b64decode(payload)
        except Exception as exc:  # noqa: BLE001 - 统一转成 CryptoError
            raise CryptoError(f"{table}.{column} 密文编码损坏") from exc
        if len(raw) <= _NONCE_BYTES:
            raise CryptoError(f"{table}.{column} 密文长度非法")
        nonce, ct = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
        try:
            return self._aead.decrypt(nonce, ct, _aad(table, column)).decode("utf-8")
        except (InvalidTag, ValueError) as exc:
            raise CryptoError(f"{table}.{column} 解密失败") from exc

    def encrypt_int(self, table: str, column: str, value) -> str:
        if value is None:
            return None
        return self.encrypt_text(table, column, str(int(value)))

    def decrypt_int(self, table: str, column: str, token) -> int:
        if token is None:
            return None
        text = self.decrypt_text(table, column, token)
        try:
            return int(text)
        except (TypeError, ValueError) as exc:
            raise CryptoError(f"{table}.{column} 解密后不是整数") from exc
