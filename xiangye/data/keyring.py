"""主密钥管理。

Windows 上用 DPAPI（CryptProtectData）包裹 32 字节随机主密钥，等价于 Android 的 Keystore：
- 密钥本身只以「当前 Windows 用户可解」的密文落盘，别的账户复制走也解不开。
- 文件存在但解不开时抛 KeyUnavailableError，由 UI 明确报错；绝不静默重建库。
- 测试注入 StaticKeyProvider，不依赖 Windows。
"""

import ctypes
import ctypes.wintypes as wt
import os
import sys
from pathlib import Path
from typing import Optional

KEY_FILE_NAME = "secret.bin"
KEY_MAGIC = b"XYKEY1\0"
ENTROPY = b"xiangye-desktop-v1"
KEY_BYTES = 32

APP_DIR_NAME = "Xiangye"


class KeyUnavailableError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code  # key_invalidated | decrypt_failed | native_unavailable | io_error
        self.detail = detail


def default_data_dir() -> Path:
    override = os.environ.get("XIANGYE_DATA_DIR")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path.home() / f".{APP_DIR_NAME.lower()}"


class StaticKeyProvider:
    """测试用：直接持有一把密钥，不做平台保护。"""

    def __init__(self, key: Optional[bytes] = None):
        self._key = key or os.urandom(KEY_BYTES)

    def get_key(self) -> bytes:
        return self._key


if sys.platform == "win32":
    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wt.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptProtectData.restype = wt.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wt.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    _crypt32.CryptUnprotectData.restype = wt.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p

    CRYPTPROTECT_UI_FORBIDDEN = 0x01

    def _make_blob(data: bytes):
        buffer = ctypes.create_string_buffer(data, len(data))
        blob = _DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        return blob, buffer

    def dpapi_protect(data: bytes) -> bytes:
        in_blob, _in_buf = _make_blob(data)
        entropy_blob, _entropy_buf = _make_blob(ENTROPY)
        out_blob = _DATA_BLOB()
        ok = _crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise KeyUnavailableError("native_unavailable", f"DPAPI 加密失败：{ctypes.get_last_error()}")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            _kernel32.LocalFree(out_blob.pbData)

    def dpapi_unprotect(data: bytes) -> bytes:
        in_blob, _in_buf = _make_blob(data)
        entropy_blob, _entropy_buf = _make_blob(ENTROPY)
        out_blob = _DATA_BLOB()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            ctypes.byref(entropy_blob),
            None,
            None,
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not ok:
            raise KeyUnavailableError("decrypt_failed", "DPAPI 解密失败（密钥不属于当前用户或被清除）")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            _kernel32.LocalFree(out_blob.pbData)

else:  # pragma: no cover - 仅 Windows 运行时使用
    def dpapi_protect(_data: bytes) -> bytes:
        raise KeyUnavailableError("native_unavailable", "DPAPI 仅在 Windows 可用")

    def dpapi_unprotect(_data: bytes) -> bytes:
        raise KeyUnavailableError("native_unavailable", "DPAPI 仅在 Windows 可用")


class DpapiKeyProvider:
    """首次运行生成主密钥并用 DPAPI 包裹；之后只读不解包失败即报错。"""

    def __init__(self, directory: Optional[Path] = None):
        self.directory = Path(directory) if directory else default_data_dir()
        self.path = self.directory / KEY_FILE_NAME

    def get_key(self) -> bytes:
        if not self.path.exists():
            return self._create()
        return self._load()

    def _create(self) -> bytes:
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise KeyUnavailableError("io_error", f"无法创建数据目录：{exc}") from exc
        key = os.urandom(KEY_BYTES)
        protected = dpapi_protect(KEY_MAGIC + key)
        tmp = self.path.with_suffix(".tmp")
        try:
            with open(tmp, "wb") as fh:
                fh.write(protected)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except OSError as exc:
            raise KeyUnavailableError("io_error", f"无法写入密钥文件：{exc}") from exc
        return key

    def _load(self) -> bytes:
        try:
            raw = self.path.read_bytes()
        except OSError as exc:
            raise KeyUnavailableError("io_error", f"无法读取密钥文件：{exc}") from exc
        if not raw:
            raise KeyUnavailableError("decrypt_failed", "密钥文件为空")
        plain = dpapi_unprotect(raw)
        if not plain.startswith(KEY_MAGIC):
            raise KeyUnavailableError("key_invalidated", "密钥文件格式不匹配")
        key = plain[len(KEY_MAGIC) :]
        if len(key) != KEY_BYTES:
            raise KeyUnavailableError("key_invalidated", "密钥长度异常")
        return key
