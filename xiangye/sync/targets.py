"""同步传输目标：本地文件夹 / 内存（测试）/ WebDAV / S3 兼容存储。

共同约定：
- 只负责搬运字节，不解析内容；provider 永远看不到明文。
- upload 先写临时对象再原子替换，失败/取消不留下半个正式对象。
- download/upload 都接受 progress(phase, done, total) 与 cancelled() 回调。
"""

import hashlib
import hmac
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote, urlsplit

from .package import SyncError

CHUNK = 64 * 1024
Progress = Optional[Callable[[str, int, int], None]]
Cancelled = Optional[Callable[[], bool]]


def _check(cancelled: Cancelled) -> None:
    if cancelled is not None and cancelled():
        raise SyncError("cancelled", "同步已取消，未改动任何数据。")


def _report(progress: Progress, phase: str, done: int, total: int) -> None:
    if progress is not None:
        progress(phase, int(done), int(total))


class SyncTarget:
    kind = ""

    def describe(self) -> str:
        return self.kind

    def download(self, progress: Progress = None, cancelled: Cancelled = None) -> Optional[bytes]:
        raise NotImplementedError

    def upload(self, data: bytes, progress: Progress = None, cancelled: Cancelled = None) -> None:
        raise NotImplementedError


class LocalDirTarget(SyncTarget):
    """本地文件夹（也适用于已挂载的网盘/WebDAV 盘符）。"""

    kind = "local"

    def __init__(self, root: str, filename: str = "xiangye-sync.bin"):
        if not root:
            raise SyncError("not_configured", "请填写同步文件夹路径。")
        self.root = Path(root).expanduser()
        self.path = self.root / filename

    def describe(self) -> str:
        return f"本地文件夹：{self.path}"

    def download(self, progress=None, cancelled=None) -> Optional[bytes]:
        _check(cancelled)
        if not self.path.exists():
            return None
        total = self.path.stat().st_size
        buffer = bytearray()
        with open(self.path, "rb") as handle:
            while True:
                _check(cancelled)
                chunk = handle.read(CHUNK)
                if not chunk:
                    break
                buffer.extend(chunk)
                _report(progress, "download", len(buffer), total)
        return bytes(buffer)

    def upload(self, data: bytes, progress=None, cancelled=None) -> None:
        _check(cancelled)
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise SyncError("io_error", f"无法创建同步目录：{exc}") from exc
        tmp = self.path.with_name(f"{self.path.name}.tmp-{uuid.uuid4().hex}")
        total = len(data)
        try:
            with open(tmp, "wb") as handle:
                written = 0
                while written < total:
                    _check(cancelled)
                    chunk = data[written : written + CHUNK]
                    handle.write(chunk)
                    written += len(chunk)
                    _report(progress, "upload", written, total)
                handle.flush()
                os.fsync(handle.fileno())
            _check(cancelled)
            os.replace(tmp, self.path)
        except SyncError:
            tmp.unlink(missing_ok=True)
            raise
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise SyncError("io_error", f"写入同步文件失败：{exc}") from exc


class MemoryTarget(SyncTarget):
    """测试/演示用：把包放在内存里，行为与正式对象一致。"""

    kind = "memory"

    def __init__(self):
        self.data: Optional[bytes] = None
        self.uploads = 0

    def describe(self) -> str:
        return "内存目标（测试）"

    def download(self, progress=None, cancelled=None) -> Optional[bytes]:
        _check(cancelled)
        _report(progress, "download", len(self.data or b""), len(self.data or b""))
        return self.data

    def upload(self, data: bytes, progress=None, cancelled=None) -> None:
        _check(cancelled)
        _report(progress, "upload", len(data), len(data))
        self.data = bytes(data)
        self.uploads += 1


class WebDAVTarget(SyncTarget):
    """WebDAV：PUT 到临时路径，再用 MOVE 原子替换。"""

    kind = "webdav"

    def __init__(
        self,
        url: str,
        username: str = "",
        password: str = "",
        timeout: int = 30,
    ):
        if not url:
            raise SyncError("not_configured", "请填写 WebDAV 地址。")
        self.url = url.rstrip("/")
        self.username = username or ""
        self.password = password or ""
        self.timeout = timeout

    def describe(self) -> str:
        return f"WebDAV：{self.url}"

    def _requests(self):
        try:
            import requests  # 延迟导入：没有 requests 时其余功能不受影响
        except ImportError as exc:  # pragma: no cover - 当前环境已安装
            raise SyncError("missing_dependency", "WebDAV 同步需要 requests 库。") from exc
        return requests

    def _auth(self):
        if self.username:
            return (self.username, self.password)
        return None

    def download(self, progress=None, cancelled=None) -> Optional[bytes]:
        requests = self._requests()
        try:
            response = requests.get(
                self.url, auth=self._auth(), timeout=self.timeout, stream=True
            )
        except requests.RequestException as exc:
            raise SyncError("network", f"WebDAV 连接失败：{exc}") from exc
        if response.status_code == 404:
            response.close()
            return None
        if response.status_code in (401, 403):
            response.close()
            raise SyncError("unauthorized", "WebDAV 认证失败，请检查用户名与密码。")
        if response.status_code >= 400:
            response.close()
            raise SyncError("network", f"WebDAV 下载失败（HTTP {response.status_code}）。")
        _check(cancelled)
        total = int(response.headers.get("Content-Length") or 0)
        buffer = bytearray()
        try:
            for chunk in response.iter_content(CHUNK):
                _check(cancelled)
                buffer.extend(chunk)
                _report(progress, "download", len(buffer), total)
        finally:
            response.close()
        return bytes(buffer)

    def _discard_temp(self, url: str) -> None:
        """尽力清理临时对象；清理失败不影响已抛出的主错误。"""
        try:
            self._requests().delete(url, auth=self._auth(), timeout=self.timeout)
        except Exception:  # noqa: BLE001 - 清理是尽力而为
            pass

    def upload(self, data: bytes, progress=None, cancelled=None) -> None:
        requests = self._requests()
        temp_url = f"{self.url}.tmp-{uuid.uuid4().hex}"
        try:
            _report(progress, "upload", 0, len(data))
            _check(cancelled)
            response = requests.put(
                temp_url, data=data, auth=self._auth(), timeout=self.timeout
            )
            if response.status_code in (401, 403):
                raise SyncError("unauthorized", "WebDAV 认证失败，请检查用户名与密码。")
            if response.status_code >= 400:
                raise SyncError("network", f"WebDAV 上传失败（HTTP {response.status_code}）。")
            _report(progress, "upload", len(data), len(data))
            _check(cancelled)
            parts = urlsplit(self.url)
            destination = f"{parts.scheme}://{parts.netloc}{parts.path}"
            move = requests.request(
                "MOVE",
                temp_url,
                headers={"Destination": destination, "Overwrite": "T"},
                auth=self._auth(),
                timeout=self.timeout,
            )
            if move.status_code >= 400:
                raise SyncError(
                    "network",
                    f"WebDAV 原子替换失败（HTTP {move.status_code}），正式文件未改动。",
                )
        except SyncError:
            self._discard_temp(temp_url)
            raise
        except requests.RequestException as exc:
            self._discard_temp(temp_url)
            raise SyncError("network", f"WebDAV 上传中断：{exc}") from exc


class S3Target(SyncTarget):
    """S3 兼容存储：PUT 临时对象 → Copy 到正式键 → 删除临时对象。"""

    kind = "s3"

    def __init__(
        self,
        endpoint: str,
        bucket: str,
        object_key: str,
        region: str = "us-east-1",
        access_key: str = "",
        secret_key: str = "",
        timeout: int = 30,
        session_token: str = "",
    ):
        if not endpoint or not bucket or not object_key:
            raise SyncError("not_configured", "请填写 endpoint、bucket 与对象键。")
        self.endpoint = endpoint.rstrip("/")
        self.bucket = bucket
        self.object_key = object_key.lstrip("/")
        self.region = region or "us-east-1"
        self.access_key = access_key
        self.secret_key = secret_key
        self.session_token = session_token
        self.timeout = timeout

    def describe(self) -> str:
        return f"S3：{self.endpoint}/{self.bucket}/{self.object_key}"

    def _requests(self):
        try:
            import requests
        except ImportError as exc:  # pragma: no cover
            raise SyncError("missing_dependency", "S3 同步需要 requests 库。") from exc
        return requests

    def _url(self, key: str) -> str:
        path = f"/{self.bucket}/{key}"
        return self.endpoint + quote(path, safe="/-_.~")

    def _signed_headers(
        self, method: str, url: str, payload: bytes, extra: Optional[dict] = None
    ) -> dict:
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        datestamp = now.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(payload).hexdigest()
        parts = urlsplit(url)
        headers = {
            "host": parts.netloc,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if self.session_token:
            headers["x-amz-security-token"] = self.session_token
        for key, value in (extra or {}).items():
            headers[key.lower()] = value
        canonical_headers = "".join(
            f"{key}:{' '.join(str(value).split())}\n" for key, value in sorted(headers.items())
        )
        signed_headers = ";".join(sorted(headers))
        canonical_uri = quote(parts.path, safe="/-_.~")
        canonical_request = "\n".join(
            [method, canonical_uri, parts.query, canonical_headers, signed_headers, payload_hash]
        )
        scope = f"{datestamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )

        def sign(key: bytes, message: str) -> bytes:
            return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()

        k_date = sign(("AWS4" + self.secret_key).encode("utf-8"), datestamp)
        k_region = sign(k_date, self.region)
        k_service = sign(k_region, "s3")
        k_signing = sign(k_service, "aws4_request")
        signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        headers["authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        return {key: value for key, value in headers.items() if key != "host"}

    def download(self, progress=None, cancelled=None) -> Optional[bytes]:
        requests = self._requests()
        url = self._url(self.object_key)
        headers = self._signed_headers("GET", url, b"")
        try:
            response = requests.get(url, headers=headers, timeout=self.timeout, stream=True)
        except requests.RequestException as exc:
            raise SyncError("network", f"S3 连接失败：{exc}") from exc
        if response.status_code == 404:
            response.close()
            return None
        if response.status_code in (401, 403):
            response.close()
            raise SyncError("unauthorized", "S3 认证失败，请检查密钥与权限。")
        if response.status_code >= 400:
            response.close()
            raise SyncError("network", f"S3 下载失败（HTTP {response.status_code}）。")
        total = int(response.headers.get("Content-Length") or 0)
        buffer = bytearray()
        try:
            for chunk in response.iter_content(CHUNK):
                _check(cancelled)
                buffer.extend(chunk)
                _report(progress, "download", len(buffer), total)
        finally:
            response.close()
        return bytes(buffer)

    def _discard_temp(self, url: str) -> None:
        try:
            self._requests().delete(
                url, headers=self._signed_headers("DELETE", url, b""), timeout=self.timeout
            )
        except Exception:  # noqa: BLE001 - 清理是尽力而为
            pass

    def upload(self, data: bytes, progress=None, cancelled=None) -> None:
        requests = self._requests()
        temp_key = f"{self.object_key}.tmp-{uuid.uuid4().hex}"
        temp_url = self._url(temp_key)
        final_url = self._url(self.object_key)
        try:
            _check(cancelled)
            _report(progress, "upload", 0, len(data))
            put = requests.put(
                temp_url,
                data=data,
                headers=self._signed_headers("PUT", temp_url, data),
                timeout=self.timeout,
            )
            if put.status_code >= 400:
                raise SyncError("network", f"S3 上传失败（HTTP {put.status_code}）。")
            _report(progress, "upload", len(data), len(data))
            _check(cancelled)
            copy_headers = self._signed_headers(
                "PUT",
                final_url,
                b"",
                {"x-amz-copy-source": f"/{self.bucket}/{quote(temp_key, safe='/-_.~')}"},
            )
            copied = requests.put(final_url, data=b"", headers=copy_headers, timeout=self.timeout)
            if copied.status_code >= 400:
                raise SyncError("network", f"S3 原子替换失败（HTTP {copied.status_code}）。")
        except SyncError:
            self._discard_temp(temp_url)
            raise
        except requests.RequestException as exc:
            self._discard_temp(temp_url)
            raise SyncError("network", f"S3 上传中断：{exc}") from exc
        self._discard_temp(temp_url)


def build_target(kind: str, options: dict) -> SyncTarget:
    if kind == "local":
        return LocalDirTarget(options.get("path", ""), options.get("filename") or "xiangye-sync.bin")
    if kind == "webdav":
        return WebDAVTarget(
            options.get("url", ""),
            options.get("username", ""),
            options.get("password", ""),
        )
    if kind == "s3":
        return S3Target(
            options.get("endpoint", ""),
            options.get("bucket", ""),
            options.get("object_key", ""),
            region=options.get("region") or "us-east-1",
            access_key=options.get("access_key", ""),
            secret_key=options.get("secret_key", ""),
            session_token=options.get("session_token", ""),
        )
    raise SyncError("bad_target", f"不支持的同步目标：{kind}")
