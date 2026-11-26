"""P0 灵感闭环：迁移、缓存/保存/任务、同步与导出边界、快捷键与输入法。"""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtGui import QInputMethodEvent, QKeySequence  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QShortcut  # noqa: E402

from xiangye.data.crypto import FieldCipher  # noqa: E402
from xiangye.data.db import Database, open_database  # noqa: E402
from xiangye.data.export.bundle import build_export_bundle  # noqa: E402
from xiangye.data.repositories.inspiration import (  # noqa: E402
    cache_manual_items,
    cache_summary,
    create_task,
    find_saved_by_url,
    list_cached_items,
    list_saved,
    list_tasks,
    save_inspiration,
    set_task_state,
    soft_delete_saved,
)
from xiangye.data.schema_sql import SCHEMA_VERSION  # noqa: E402
from xiangye.data.services.boot import load_settings  # noqa: E402
from xiangye.inspiration.sources import save_interval  # noqa: E402
from xiangye.sync.merge import merge_package  # noqa: E402
from xiangye.sync.tables import snapshot  # noqa: E402
from xiangye.ui.inspiration import (  # noqa: E402
    InspirationTaskDialog,
    ManualPasteDialog,
)
from xiangye.ui.main_window import MainWindow  # noqa: E402
from xiangye.ui.shortcuts import (  # noqa: E402
    LEGACY_GLOBAL,
    SHORTCUTS,
    assert_no_conflicts,
    expand_keys,
    grouped,
    tooltip,
)

TODAY = "2026-11-26"
NOW = 1_795_600_000_000
KEY = os.urandom(32)


def make_db(root: Path, name: str = "xiangye.db") -> Database:
    db = Database(str(root / name))
    db.migrate()
    db.cipher = FieldCipher(KEY)
    return db


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_v3_database_upgrades_without_losing_rows(self):
        path = self.root / "old.db"
        connection = sqlite3.connect(path)
        connection.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE tag (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
              builtin INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL
            );
            INSERT INTO meta (key, value) VALUES ('keep', 'yes');
            INSERT INTO tag (id, name, kind, builtin, created_at)
              VALUES ('t-old', '旧标签', 'custom', 0, 1);
            PRAGMA user_version = 3;
            """
        )
        connection.commit()
        connection.close()

        db = open_database(str(path), FieldCipher(KEY))
        try:
            self.assertEqual(db.get("PRAGMA user_version")["user_version"], SCHEMA_VERSION)
            self.assertEqual(db.get("SELECT value FROM meta WHERE key='keep'")["value"], "yes")
            self.assertEqual(db.get("SELECT name FROM tag WHERE id='t-old'")["name"], "旧标签")
            tables = {
                row["name"]
                for row in db.all("SELECT name FROM sqlite_master WHERE type='table'")
            }
            for name in (
                "inspiration_source",
                "inspiration_batch",
                "inspiration_item",
                "inspiration_saved",
                "inspiration_task",
            ):
                self.assertIn(name, tables)
        finally:
            db.close()

    def test_future_schema_refuses_and_keeps_data(self):
        path = self.root / "future.db"
        connection = sqlite3.connect(path)
        connection.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO meta (key, value) VALUES ('keep', 'yes');
            PRAGMA user_version = 99;
            """
        )
        connection.commit()
        connection.close()

        with self.assertRaises(RuntimeError):
            open_database(str(path), FieldCipher(KEY))

        connection = sqlite3.connect(path)
        try:
            row = connection.execute("SELECT value FROM meta WHERE key='keep'").fetchone()
            self.assertEqual(row[0], "yes")
        finally:
            connection.close()


class RepositoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_manual_cache_save_and_task_flow(self):
        written = cache_manual_items(
            self.db,
            [("一篇值得读的文章", "https://example.com/a"), ("只有标题的一条", "")],
            NOW,
        )
        self.assertEqual(written, 2)
        items = list_cached_items(self.db, 10)
        self.assertEqual([item.title for item in items], ["一篇值得读的文章", "只有标题的一条"])
        summary = cache_summary(self.db)
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["last_at"], NOW)

        saved, created = save_inspiration(
            self.db, items[0].title, items[0].url, items[0].source_name, NOW, item_id=items[0].id
        )
        self.assertTrue(created)
        again, created_again = save_inspiration(
            self.db, items[0].title, items[0].url, items[0].source_name, NOW
        )
        self.assertFalse(created_again)
        self.assertEqual(saved.id, again.id)
        self.assertEqual(len(list_saved(self.db)), 1)

        # 只有标题的条目允许重复保存（空链接不参与去重）
        save_inspiration(self.db, items[1].title, "", items[1].source_name, NOW)
        save_inspiration(self.db, "另一条只有标题", "", items[1].source_name, NOW)
        self.assertEqual(len(list_saved(self.db)), 3)

        task = create_task(
            self.db, saved.title, TODAY, NOW, habit_id="h1", saved_id=saved.id
        )
        self.assertEqual(task.state, "pending")
        self.assertEqual(task.habit_id, "h1")
        set_task_state(self.db, task.id, "done", NOW + 1)
        tasks = list_tasks(self.db, TODAY)
        self.assertEqual(tasks[0].state, "done")

        soft_delete_saved(self.db, saved.id, NOW + 2)
        self.assertIsNone(find_saved_by_url(self.db, "https://example.com/a"))


class BoundaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = make_db(self.root, "a.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_cache_not_synced_or_exported(self):
        cache_manual_items(self.db, [("缓存条目", "https://example.com/cache")], NOW)
        saved, _ = save_inspiration(
            self.db, "存下来的", "https://example.com/saved", "手动粘贴", NOW, note="备注"
        )
        create_task(self.db, "今天要做", TODAY, NOW, saved_id=saved.id, note="任务备注")

        tables = snapshot(self.db)
        self.assertIn("inspiration_saved", tables)
        self.assertIn("inspiration_task", tables)
        self.assertNotIn("inspiration_item", tables)
        self.assertNotIn("inspiration_batch", tables)
        self.assertNotIn("inspiration_source", tables)
        self.assertEqual(tables["inspiration_saved"][0]["note"], "备注")
        self.assertEqual(tables["inspiration_task"][0]["note"], "任务备注")

        bundle = build_export_bundle(self.db, NOW)
        self.assertIn("inspirations_saved.csv", bundle["files"])
        self.assertIn("inspiration_tasks.csv", bundle["files"])
        self.assertNotIn("inspiration_item.csv", bundle["files"])
        payload = __import__("json").loads(bundle["files"]["full.json"])
        self.assertEqual(payload["inspirations_saved"][0]["note"], "备注")
        self.assertEqual(payload["inspiration_tasks"][0]["state"], "pending")

        other = make_db(self.root, "b.db")
        try:
            report = merge_package(other, tables, 0, NOW + 10)
            self.assertGreaterEqual(report.inserted, 2)
            self.assertEqual(len(list_saved(other)), 1)
            self.assertEqual(len(list_tasks(other, TODAY)), 1)
            self.assertEqual(list_cached_items(other, 10), [])
        finally:
            other.close()

    def test_soft_delete_is_a_tombstone_in_snapshot(self):
        saved, _ = save_inspiration(
            self.db, "要删除的", "https://example.com/del", "手动粘贴", NOW
        )
        soft_delete_saved(self.db, saved.id, NOW + 1)
        row = snapshot(self.db)["inspiration_saved"][0]
        self.assertIsNotNone(row["deleted_at"])


class ShortcutRegistryTest(unittest.TestCase):
    def test_no_conflicts_and_legacy_preserved(self):
        assert_no_conflicts()
        keys = []
        for item in SHORTCUTS:
            if item.scope != "对话框":
                keys.extend(expand_keys(item.keys))
        self.assertEqual(len(keys), len(set(keys)))
        for legacy in ("Ctrl+N", "Ctrl+E", "Ctrl+L", "F5", "Ctrl+1", "Ctrl+7"):
            self.assertIn(legacy, keys)
            self.assertIn(legacy, LEGACY_GLOBAL)

    def test_tooltip_and_groups(self):
        self.assertEqual(tooltip("存为灵感", "Alt+S"), "存为灵感（Alt+S）")
        self.assertEqual(tooltip("灵感库"), "灵感库")
        self.assertEqual(len(expand_keys("Ctrl+1..7")), 7)
        groups = dict(grouped())
        self.assertIn("全局", groups)
        self.assertIn("灵感", groups)


class ImeAndDialogsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    @staticmethod
    def _preedit(widget, text: str) -> None:
        QApplication.sendEvent(widget, QInputMethodEvent(text, []))

    @staticmethod
    def _commit(widget) -> None:
        event = QInputMethodEvent()
        event.setCommitString("")
        QApplication.sendEvent(widget, event)

    def test_enter_ignored_while_composing_and_works_after_commit(self):
        dialog = InspirationTaskDialog(self.db, "看一篇文章", TODAY, lambda: NOW)
        dialog.show()
        QApplication.processEvents()
        self.assertIs(self.app.focusWidget(), dialog.title_edit)
        self.assertTrue(dialog.save_button.isEnabled())
        dialog.title_edit.deselect()

        self._preedit(dialog.title_edit, "kan")
        QTest.keyClick(dialog.title_edit, Qt.Key_Return)
        self.assertIsNone(dialog.task)

        self._commit(dialog.title_edit)
        dialog.title_edit.setText("看一篇文章")
        QTest.keyClick(dialog.title_edit, Qt.Key_Return)
        self.assertIsNotNone(dialog.task)
        self.assertEqual(dialog.task.title, "看一篇文章")
        dialog.close()

    def test_ctrl_enter_bypasses_composing_and_empty_disables(self):
        dialog = InspirationTaskDialog(self.db, "看一篇文章", TODAY, lambda: NOW)
        dialog.show()
        QApplication.processEvents()
        dialog.title_edit.deselect()
        self._preedit(dialog.title_edit, "kan")
        shortcut = next(
            child
            for child in dialog.findChildren(QShortcut)
            if child.key().toString() == "Ctrl+Return"
        )
        shortcut.activated.emit()
        self.assertIsNotNone(dialog.task)
        dialog.close()

        empty = InspirationTaskDialog(self.db, "", TODAY, lambda: NOW)
        self.assertFalse(empty.save_button.isEnabled())
        empty.close()

    def test_manual_paste_parses_and_requires_input(self):
        dialog = ManualPasteDialog(self.db, lambda: NOW)
        self.assertFalse(dialog.save_button.isEnabled())
        dialog.text.setPlainText("标题一 | https://example.com/a\n只有标题")
        self.assertTrue(dialog.save_button.isEnabled())
        shortcut = next(
            child
            for child in dialog.findChildren(QShortcut)
            if child.key().toString() == "Ctrl+Return"
        )
        shortcut.activated.emit()
        self.assertEqual(dialog.written, 2)
        dialog.close()

    def test_today_page_saves_and_selects_item(self):
        cache_manual_items(
            self.db,
            [("第一条", "https://example.com/1"), ("第二条", "https://example.com/2")],
            NOW,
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
            self.assertEqual(page.insp_list.count(), 2)
            self.assertEqual(page.insp_list.currentRow(), 0)
            page._save_item(0)
            self.assertIsNotNone(find_saved_by_url(self.db, "https://example.com/1"))
            self.assertEqual(page.insp_list.currentRow(), 0)
        finally:
            QApplication.instance().removeEventFilter(window)
            window.close()
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
