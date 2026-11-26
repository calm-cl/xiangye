"""同步包格式：客户端加密的整包。

布局：MAGIC | 4 字节 header 长度 | header(JSON) | nonce(12) | AES-256-GCM 密文

- 密钥由同步口令 + 每包随机盐派生（PBKDF2），provider 只看到密文和 header。
- header 参与 AAD，篡改版本/模式/盐都会导致解密失败。
- 口令错误一律抛 wrong_passphrase；调用方只提示，不解包、不覆盖本地或远端。
"""

import json
import os
import struct
from dataclasses import dataclass
from typing import Dict, List

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..auth.kdf import (
    DEFAULT_ALGO,
    DEFAULT_ITERATIONS,
    MIN_ITERATIONS,
    b64d,
    b64e,
    derive_kek,
    new_salt,
)
from ..data.schema_sql import SCHEMA_VERSION

MAGIC = b"XYSNC1\0"
FORMAT_VERSION = 1
MODE_FULL = "full"
MAX_HEADER_BYTES = 64 * 1024
MAX_ITERATIONS = 5_000_000


class SyncError(Exception):
    def __init__(self, code: str, message: str, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


@dataclass
class Package:
    header: dict
    schema: int
    tables: Dict[str, List[dict]]

    @property
    def created_at(self) -> int:
        return int(self.header.get("created_at") or 0)


def create_package(
    tables: Dict[str, List[dict]],
    passphrase: str,
    now_ms: int,
    iterations: int = DEFAULT_ITERATIONS,
    device: str = "desktop",
    schema: int = SCHEMA_VERSION,
    version: int = FORMAT_VERSION,
    mode: str = MODE_FULL,
) -> bytes:
    if not passphrase:
        raise SyncError("no_passphrase", "同步口令不能为空。")
    salt = new_salt()
    key = derive_kek(passphrase, salt, iterations)
    payload = json.dumps(
        {"schema": int(schema), "tables": tables}, ensure_ascii=False
    ).encode("utf-8")
    # AES-GCM 的 tag 固定 16 字节，因此密文总长可提前算出并写进头部：
    # 下载被截断时能在解密前判定为“不完整”，而不是误报“口令错误”。
    body_len = 12 + len(payload) + 16
    header = {
        "v": int(version),
        "mode": mode,
        "kdf": DEFAULT_ALGO,
        "iter": int(iterations),
        "salt": b64e(salt),
        "schema": int(schema),
        "created_at": int(now_ms),
        "device": device,
        "body_len": body_len,
    }
    header_bytes = json.dumps(header, ensure_ascii=False, sort_keys=True).encode("utf-8")
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, payload, MAGIC + header_bytes)
    return MAGIC + struct.pack(">I", len(header_bytes)) + header_bytes + nonce + ciphertext


def read_package(data: bytes, passphrase: str) -> Package:
    if not isinstance(data, (bytes, bytearray)):
        raise SyncError("not_package", "远端内容不是向野同步包。")
    data = bytes(data)
    if len(data) <= len(MAGIC) + 4 or not data.startswith(MAGIC):
        raise SyncError("not_package", "远端内容不是向野同步包（文件头不匹配）。")
    header_len = struct.unpack(">I", data[len(MAGIC) : len(MAGIC) + 4])[0]
    if header_len <= 0 or header_len > MAX_HEADER_BYTES:
        raise SyncError("corrupt", "同步包头部长度异常，可能是不完整的包。")
    start = len(MAGIC) + 4
    end = start + header_len
    if len(data) <= end + 12:
        raise SyncError("corrupt", "同步包不完整（可能只传了一半）。")
    header_bytes = data[start:end]
    try:
        header = json.loads(header_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SyncError("corrupt", "同步包头部无法解析。", str(exc)) from exc

    if int(header.get("v") or 0) != FORMAT_VERSION:
        raise SyncError("incompatible", "同步包版本不受支持，请升级程序。")
    body_len = int(header.get("body_len") or 0)
    if body_len <= 0 or len(data) - end != body_len:
        raise SyncError("corrupt", "同步包不完整（可能只传了一半），未做任何改动。")
    if header.get("mode") != MODE_FULL:
        raise SyncError("incompatible", "同步模式不兼容（需要整包模式）。")
    if header.get("kdf") != DEFAULT_ALGO:
        raise SyncError("incompatible", "同步包使用了不支持的 KDF。")
    iterations = int(header.get("iter") or 0)
    if iterations < MIN_ITERATIONS or iterations > MAX_ITERATIONS:
        raise SyncError("incompatible", "同步包 KDF 参数超出允许范围。")
    try:
        salt = b64d(header.get("salt") or "")
    except Exception as exc:  # noqa: BLE001
        raise SyncError("corrupt", "同步包盐损坏。", str(exc)) from exc

    key = derive_kek(passphrase, salt, iterations)
    nonce = data[end : end + 12]
    ciphertext = data[end + 12 :]
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, MAGIC + header_bytes)
    except (InvalidTag, ValueError) as exc:
        raise SyncError("wrong_passphrase", "同步口令不正确，未做任何改动。") from exc
    try:
        payload = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SyncError("corrupt", "同步包内容无法解析。", str(exc)) from exc

    schema = int(payload.get("schema") or header.get("schema") or 0)
    if schema > SCHEMA_VERSION:
        raise SyncError("incompatible", "同步包来自更新版本的程序，请升级后再同步。")
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        raise SyncError("corrupt", "同步包缺少表数据。")
    cleaned: Dict[str, List[dict]] = {}
    for name, rows in tables.items():
        if isinstance(name, str) and isinstance(rows, list):
            cleaned[name] = [row for row in rows if isinstance(row, dict)]
    return Package(header=header, schema=schema, tables=cleaned)
