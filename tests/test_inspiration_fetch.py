"""P1 内置源：解析器、失败降级、源开关与缓存替换，全部用本地 fixture。"""

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import requests  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from xiangye.data.crypto import FieldCipher  # noqa: E402
from xiangye.data.db import Database  # noqa: E402
from xiangye.data.services.boot import load_settings  # noqa: E402
from xiangye.data.repositories.inspiration import (  # noqa: E402
    cache_fetched_items,
    cache_manual_items,
    list_cached_items,
)
from xiangye.inspiration import (  # noqa: E402
    FetchedItem,
    FetchReport,
    Source,
    SourceResult,
    enabled_sources,
    ensure_builtin_sources,
    fetch_sources,
    load_interval,
    record_source_result,
    save_interval,
    set_source_enabled,
)
from xiangye.inspiration.fetch import (  # noqa: E402
    MAX_BYTES,
    parse_rss,
    parse_v2ex,
)
from xiangye.inspiration.sources import list_source_configs  # noqa: E402
from xiangye.ui.main_window import MainWindow  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "inspiration"
KEY = os.urandom(32)
NOW = 1_795_600_000_000
TODAY = "2026-11-26"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def make_db(root: Path) -> Database:
    db = Database(str(root / "xiangye.db"))
    db.migrate()
    db.cipher = FieldCipher(KEY)
    return db


class FakeCookies:
    def clear(self) -> None:
        pass


class FakeResponse:
    def __init__(self, body: bytes = b"", status: int = 200, headers=None):
        self._body = body
        self.status_code = status
        self.headers = headers or {}

    def iter_content(self, size: int):
        for index in range(0, len(self._body), size):
            yield self._body[index : index + size]


class FakeSession:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []
        self.cookies = FakeCookies()

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        value = self.mapping[url]
        if isinstance(value, list):
            value = value.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value


class ParserTest(unittest.TestCase):
    def test_v2ex_parses_title_and_link(self):
        entries = parse_v2ex(fixture("v2ex_hot.json"))
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0][0], "如果把每周复盘压缩成一页纸")
        self.assertTrue(entries[0][1].startswith("https://www.v2ex.com/t/"))

    def test_v2ex_limits_to_fifty(self):
        payload = json.dumps(
            [{"id": index, "title": f"条目 {index}"} for index in range(60)]
        ).encode("utf-8")
        self.assertEqual(len(parse_v2ex(payload)), 50)

    def test_rss_and_cdata(self):
        entries = parse_rss(fixture("sspai_feed.xml"))
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[1][0], "一张纸管理一周：轻量复盘模板")

    def test_atom_alternate_link(self):
        entries = parse_rss(fixture("atom_feed.xml"))
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0][1], "https://example.com/atom/1")

    def test_empty_feed_returns_empty(self):
        self.assertEqual(parse_rss(fixture("empty_feed.xml")), [])

    def test_malformed_payloads_raise_parse_error(self):
        from xiangye.inspiration.fetch import FetchError

        with self.assertRaises(FetchError) as json_error:
            parse_v2ex(fixture("malformed.json"))
        self.assertEqual(json_error.exception.code, "parse_error")
        with self.assertRaises(FetchError) as xml_error:
            parse_rss(fixture("malformed.xml"))
        self.assertEqual(xml_error.exception.code, "parse_error")


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.v2ex = Source(
            "v2ex-hot", "V2EX 热门", "v2ex", "https://www.v2ex.com/api/topics/hot.json"
        )

    def test_success_and_no_credentials(self):
        session = FakeSession({self.v2ex.url: FakeResponse(fixture("v2ex_hot.json"))})
        report = fetch_sources([self.v2ex], session)
        self.assertEqual(len(report.items), 2)
        self.assertEqual(report.items[0].rank, 1)
        self.assertEqual(report.items[0].source_name, "V2EX 热门")
        headers = session.calls[0][1]["headers"]
        lowered = {key.lower() for key in headers}
        self.assertNotIn("authorization", lowered)
        self.assertNotIn("cookie", lowered)
        self.assertIn("Xiangye", headers["User-Agent"])

    def test_http_404_is_reported_without_retry(self):
        session = FakeSession({self.v2ex.url: FakeResponse(b"", 404)})
        report = fetch_sources([self.v2ex], session)
        self.assertEqual(report.errors, [("v2ex-hot", "http_404")])
        self.assertEqual(len(session.calls), 1)

    def test_timeout_retries_once_then_degrades(self):
        session = FakeSession({self.v2ex.url: requests.Timeout()})
        report = fetch_sources([self.v2ex], session)
        self.assertEqual(report.errors, [("v2ex-hot", "timeout")])
        self.assertEqual(len(session.calls), 2)

    def test_5xx_retries_and_can_recover(self):
        session = FakeSession(
            {
                self.v2ex.url: [
                    FakeResponse(b"", 503),
                    FakeResponse(fixture("v2ex_hot.json")),
                ]
            }
        )
        report = fetch_sources([self.v2ex], session)
        self.assertEqual(len(report.items), 2)
        self.assertEqual(report.errors, [])

    def test_structure_change_is_parse_error(self):
        session = FakeSession({self.v2ex.url: FakeResponse(fixture("structure_changed.json"))})
        report = fetch_sources([self.v2ex], session)
        self.assertEqual(report.errors, [("v2ex-hot", "parse_error")])

    def test_empty_list_is_success_with_no_items(self):
        session = FakeSession({self.v2ex.url: FakeResponse(fixture("empty_list.json"))})
        report = fetch_sources([self.v2ex], session)
        self.assertEqual(report.items, [])
        self.assertEqual(report.errors, [])

    def test_response_over_limit_is_rejected(self):
        body = b"x" * (MAX_BYTES + 1)
        session = FakeSession(
            {self.v2ex.url: FakeResponse(body, headers={"Content-Length": str(len(body))})}
        )
        report = fetch_sources([self.v2ex], session)
        self.assertEqual(report.errors, [("v2ex-hot", "too_large")])

    def test_hn_details_and_fallback_url(self):
        base = "https://hacker-news.firebaseio.com/v0"
        source = Source("hn-top", "Hacker News", "hn_top", f"{base}/topstories.json")
        session = FakeSession(
            {
                source.url: FakeResponse(fixture("hn_beststories.json")),
                f"{base}/item/101.json": FakeResponse(fixture("hn_item_101.json")),
                f"{base}/item/102.json": FakeResponse(fixture("hn_item_102.json")),
                f"{base}/item/103.json": FakeResponse(fixture("hn_item_103.json")),
            }
        )
        report = fetch_sources([source], session)
        self.assertEqual(len(report.items), 2)
        self.assertEqual(report.items[1].url, "https://news.ycombinator.com/item?id=102")

    def test_hn_all_item_failures_report_error(self):
        base = "https://hacker-news.firebaseio.com/v0"
        source = Source("hn-top", "Hacker News", "hn_top", f"{base}/topstories.json")
        session = FakeSession(
            {
                source.url: FakeResponse(b"[101, 102]"),
                f"{base}/item/101.json": requests.Timeout(),
                f"{base}/item/102.json": requests.Timeout(),
            }
        )
        report = fetch_sources([source], session)
        self.assertEqual(report.errors, [("hn-top", "network")])

    def test_partial_failure_keeps_successful_source(self):
        rss = Source("sspai-feed", "少数派", "rss", "https://sspai.com/feed")
        session = FakeSession(
            {
                self.v2ex.url: FakeResponse(b"", 500),
                rss.url: FakeResponse(fixture("sspai_feed.xml")),
            }
        )
        report = fetch_sources([self.v2ex, rss], session)
        self.assertEqual(len(report.items), 2)
        self.assertEqual(report.errors, [("v2ex-hot", "http_5xx")])


class SourceConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_defaults_are_two_enabled_and_toggle_persists(self):
        ensure_builtin_sources(self.db, NOW)
        configs = list_source_configs(self.db)
        self.assertEqual([config.id for config in configs], [
            "v2ex-hot", "sspai-feed", "hn-top", "solidot-feed"
        ])
        enabled = [config.id for config in configs if config.enabled]
        self.assertEqual(enabled, ["sspai-feed", "solidot-feed"])
        self.assertEqual(load_interval(self.db), 30)

        set_source_enabled(self.db, "solidot-feed", False, NOW)
        ensure_builtin_sources(self.db, NOW + 1)
        enabled_after = [config.id for config in list_source_configs(self.db) if config.enabled]
        self.assertEqual(enabled_after, ["sspai-feed"])
        self.assertTrue(all(source.id != "solidot-feed" for source in enabled_sources(self.db)))

        save_interval(self.db, 15)
        self.assertEqual(load_interval(self.db), 15)

    def test_source_result_records_error_then_success(self):
        ensure_builtin_sources(self.db, NOW)
        record_source_result(self.db, "v2ex-hot", "timeout", NOW)
        config = next(c for c in list_source_configs(self.db) if c.id == "v2ex-hot")
        self.assertEqual(config.last_error, "timeout")
        record_source_result(self.db, "v2ex-hot", None, NOW + 10)
        config = next(c for c in list_source_configs(self.db) if c.id == "v2ex-hot")
        self.assertIsNone(config.last_error)
        self.assertEqual(config.last_ok_at, NOW + 10)


class CacheReplacementTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_refresh_replaces_auto_items_but_keeps_manual(self):
        cache_manual_items(self.db, [("手动一条", "https://example.com/manual")], NOW - 1000)
        first = [
            FetchedItem("v2ex-hot", "V2EX 热门", "旧热点一", "https://example.com/old1", 1),
            FetchedItem("sspai-feed", "少数派", "旧热点二", "https://example.com/old2", 2),
        ]
        self.assertEqual(cache_fetched_items(self.db, first, NOW), 2)

        second = [
            FetchedItem("v2ex-hot", "V2EX 热门", "新热点", "https://example.com/new", 1)
        ]
        self.assertEqual(cache_fetched_items(self.db, second, NOW + 10), 1)
        titles = [item.title for item in list_cached_items(self.db, 10)]
        self.assertIn("新热点", titles)
        self.assertNotIn("旧热点一", titles)
        self.assertIn("手动一条", titles)


class DegradeUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_failed_refresh_keeps_cache_and_does_not_popup(self):
        cache_manual_items(
            self.db, [("缓存仍在", "https://example.com/cache")], NOW
        )
        save_interval(self.db, 0)
        window = MainWindow(
            self.db, load_settings(self.db), Path(self.tmp.name), "test"
        )
        try:
            window.show()
            QApplication.processEvents()
            page = window.pages["今日"]
            page.reload()
            self.assertEqual(page.insp_list.count(), 1)

            report = FetchReport(
                [SourceResult("v2ex-hot", "V2EX 热门", [], "timeout")]
            )
            page._on_fetch_done(report)
            self.assertEqual(page.insp_list.count(), 1)
            self.assertTrue(page.insp_status.text().startswith("离线"))
        finally:
            QApplication.instance().removeEventFilter(window)
            window.close()
            window.deleteLater()
