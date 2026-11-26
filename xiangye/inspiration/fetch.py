"""抓取与解析：纯网络/纯函数，不接触数据库。

- GET only；不设置 Cookie / Authorization，也不读取系统 cookie。
- 单请求 6 秒超时，整体 15 秒预算；响应体上限 512KB；单源最多 50 条。
- 超时与 5xx 只重试一次，4xx 不重试，避免无限流。
"""

import json
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

import requests

MAX_BYTES = 512 * 1024
MAX_ITEMS = 50
TOTAL_BUDGET_SECONDS = 15.0
REQUEST_TIMEOUT = (3.05, 6.0)
HEADERS = {
    "User-Agent": "Xiangye/0.1 (+https://github.com/calm-cl/xiangye)",
    "Accept": "application/json, application/rss+xml, application/xml;q=0.9, */*;q=0.5",
}


class FetchError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class FetchedItem:
    source_id: str
    source_name: str
    title: str
    url: str
    rank: int


@dataclass
class Source:
    id: str
    name: str
    parser: str
    url: str


@dataclass
class SourceResult:
    source_id: str
    source_name: str
    items: List[FetchedItem] = field(default_factory=list)
    error_code: Optional[str] = None


@dataclass
class FetchReport:
    results: List[SourceResult] = field(default_factory=list)

    @property
    def items(self) -> List[FetchedItem]:
        return [item for result in self.results for item in result.items]

    @property
    def errors(self) -> List[Tuple[str, str]]:
        return [
            (result.source_id, result.error_code)
            for result in self.results
            if result.error_code
        ]


def _valid_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def _get(session, url: str, timeout=REQUEST_TIMEOUT) -> bytes:
    try:
        response = session.get(
            url,
            headers=HEADERS,
            timeout=timeout,
            stream=True,
            allow_redirects=True,
        )
    except requests.Timeout as exc:
        raise FetchError("timeout", "请求超时") from exc
    except requests.RequestException as exc:
        raise FetchError("network", "网络不可用") from exc

    status = response.status_code
    if status >= 500:
        raise FetchError("http_5xx", f"服务端错误（HTTP {status}）")
    if status >= 400:
        raise FetchError(f"http_{status}", f"请求失败（HTTP {status}）")

    declared = response.headers.get("Content-Length")
    if declared:
        try:
            if int(declared) > MAX_BYTES:
                raise FetchError("too_large", "响应体超过 512KB")
        except ValueError:
            pass

    total = 0
    chunks = []
    for chunk in response.iter_content(8192):
        if not chunk:
            continue
        total += len(chunk)
        if total > MAX_BYTES:
            raise FetchError("too_large", "响应体超过 512KB")
        chunks.append(chunk)
    return b"".join(chunks)


def _get_with_retry(session, url: str, timeout=REQUEST_TIMEOUT) -> bytes:
    last: Optional[FetchError] = None
    for attempt in range(2):
        try:
            return _get(session, url, timeout)
        except FetchError as exc:
            last = exc
            if attempt == 0 and exc.code in ("timeout", "http_5xx"):
                time.sleep(0.2)
                continue
            raise
    raise last or FetchError("network", "网络不可用")


def parse_v2ex(body: bytes) -> List[Tuple[str, str]]:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FetchError("parse_error", "V2EX 返回的不是 JSON") from exc
    if not isinstance(data, list):
        raise FetchError("parse_error", "V2EX 返回结构变化")
    entries: List[Tuple[str, str]] = []
    for topic in data[:MAX_ITEMS]:
        if not isinstance(topic, dict):
            continue
        title = str(topic.get("title") or "").strip()
        url = str(topic.get("url") or "").strip()
        if not url and topic.get("id") is not None:
            url = f"https://www.v2ex.com/t/{topic['id']}"
        if title and _valid_url(url):
            entries.append((title, url))
    return entries


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_rss(body: bytes) -> List[Tuple[str, str]]:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise FetchError("parse_error", "RSS/Atom 解析失败") from exc

    nodes = [element for element in root.iter() if _local_name(element.tag) == "item"]
    if not nodes:
        nodes = [element for element in root.iter() if _local_name(element.tag) == "entry"]

    entries: List[Tuple[str, str]] = []
    for node in nodes[:MAX_ITEMS]:
        title = ""
        link = ""
        for child in node:
            name = _local_name(child.tag)
            if name == "title":
                title = "".join(child.itertext()).strip()
            elif name == "link":
                href = child.get("href")
                rel = child.get("rel")
                if href and (rel in (None, "alternate")):
                    link = href.strip()
                elif not href and child.text:
                    link = child.text.strip()
        if title and _valid_url(link):
            entries.append((title, link))
    return entries


def _fetch_hn(session, url: str, deadline: float) -> List[Tuple[str, str]]:
    body = _get_with_retry(session, url)
    try:
        ids = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise FetchError("parse_error", "Hacker News 返回的不是 JSON") from exc
    if not isinstance(ids, list):
        raise FetchError("parse_error", "Hacker News 返回结构变化")

    entries: List[Tuple[str, str]] = []
    failures = 0
    deadline_hit = False
    for story_id in ids[:MAX_ITEMS]:
        if time.monotonic() > deadline:
            deadline_hit = True
            break
        item_url = f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json"
        try:
            item = json.loads(
                _get_with_retry(session, item_url, timeout=(2.0, 3.0)).decode("utf-8")
            )
        except (FetchError, UnicodeDecodeError, ValueError):
            failures += 1
            continue
        if not isinstance(item, dict):
            failures += 1
            continue
        title = str(item.get("title") or "").strip()
        link = str(item.get("url") or "").strip()
        if not link:
            link = f"https://news.ycombinator.com/item?id={story_id}"
        if title and _valid_url(link):
            entries.append((title, link))
    if not entries and (failures or deadline_hit):
        raise FetchError("timeout" if deadline_hit else "network", "Hacker News 详情请求失败")
    return entries


def fetch_source(source: Source, session=None) -> SourceResult:
    session = session or requests.Session()
    try:
        if source.parser == "v2ex":
            entries = parse_v2ex(_get_with_retry(session, source.url))
        elif source.parser == "hn_top":
            entries = _fetch_hn(
                session, source.url, time.monotonic() + TOTAL_BUDGET_SECONDS
            )
        elif source.parser == "rss":
            entries = parse_rss(_get_with_retry(session, source.url))
        else:
            raise FetchError("bad_parser", f"未知解析器：{source.parser}")
    except FetchError as exc:
        return SourceResult(source.id, source.name, [], exc.code)

    items = [
        FetchedItem(source.id, source.name, title, url, rank)
        for rank, (title, url) in enumerate(entries[:MAX_ITEMS], start=1)
    ]
    return SourceResult(source.id, source.name, items, None)


def fetch_sources(sources: Sequence[Source], session=None) -> FetchReport:
    session = session or requests.Session()
    session.cookies.clear()
    report = FetchReport()
    for source in sources:
        report.results.append(fetch_source(source, session))
    return report
