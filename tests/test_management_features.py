"""本轮新增：软删恢复、成对标签、专注提醒与建议、v5 迁移。"""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from xiangye.core.focus_suggestions import build_suggestions  # noqa: E402
from xiangye.core.impulse_pairs import (  # noqa: E402
    PAIRS,
    SIDE_CLEAR,
    SIDE_IMPULSE,
    pick_pairs,
    validate_choice,
)
from xiangye.core.report.weekly import aggregate_week  # noqa: E402
from xiangye.core.timer.focus_machine import create_session  # noqa: E402
from xiangye.data.crypto import FieldCipher  # noqa: E402
from xiangye.data.db import Database  # noqa: E402
from xiangye.data.repositories.habits import (  # noqa: E402
    create_habit,
    list_habits,
    list_savings_goals,
    list_templates,
    restore_goal,
    restore_template,
    set_habit_archived,
    soft_delete_goal,
    soft_delete_template,
)
from xiangye.data.repositories.inspiration import (  # noqa: E402
    list_saved,
    restore_saved,
    soft_delete_saved,
)
from xiangye.data.repositories.ledger import (  # noqa: E402
    create_rule,
    list_reminders,
    list_rules,
    restore_rule,
    soft_delete_rule,
)
from xiangye.data.repositories.sessions import insert_session  # noqa: E402
from xiangye.data.services.boot import load_settings  # noqa: E402
from xiangye.data.services.entry import quick_entry  # noqa: E402
from xiangye.ui.dialogs import QuickEntryDialog  # noqa: E402
from xiangye.ui.main_window import MainWindow  # noqa: E402
from xiangye.core.rules.engine import plan_rule_effects  # noqa: E402

KEY = os.urandom(32)
NOW = 1_796_000_000_000


def make_db(root: Path) -> Database:
    db = Database(str(root / "xiangye.db"))
    db.migrate()
    db.cipher = FieldCipher(KEY)
    return db


class MigrationV5Test(unittest.TestCase):
    def test_v4_database_gets_new_columns_without_losing_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript(
                """
                CREATE TABLE txn (
                  id TEXT PRIMARY KEY, amount_cents TEXT NOT NULL, type TEXT NOT NULL,
                  category_id TEXT, category_name TEXT, is_impulse INTEGER NOT NULL DEFAULT 0,
                  occurred_at INTEGER NOT NULL, local_date TEXT NOT NULL,
                  source TEXT NOT NULL DEFAULT 'manual', rule_run_id TEXT, goal_id TEXT,
                  template_id TEXT, tag_ids TEXT NOT NULL DEFAULT '[]', remark TEXT,
                  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, deleted_at INTEGER
                );
                CREATE TABLE focus_session (
                  id TEXT PRIMARY KEY, state TEXT NOT NULL, start_ms INTEGER NOT NULL,
                  start_elapsed_ms INTEGER, paused_intervals TEXT NOT NULL DEFAULT '[]',
                  end_ms INTEGER, focused_ms INTEGER,
                  last_persisted_at_ms INTEGER NOT NULL,
                  max_observed_ms INTEGER NOT NULL DEFAULT 0,
                  clock_anomaly INTEGER NOT NULL DEFAULT 0, template_id TEXT, habit_id TEXT,
                  tag_ids TEXT NOT NULL DEFAULT '[]', remark TEXT,
                  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, deleted_at INTEGER
                );
                INSERT INTO txn (id, amount_cents, type, occurred_at, local_date, created_at, updated_at)
                VALUES ('t1', '100', 'expense', 1, '2026-11-20', 1, 1);
                INSERT INTO focus_session (id, state, start_ms, last_persisted_at_ms, created_at, updated_at)
                VALUES ('s1', 'committed', 1, 1, 1, 1);
                PRAGMA user_version = 4;
                """
            )
            conn.commit()
            conn.close()

            db = Database(str(path))
            db.migrate()
            self.assertEqual(db.get("PRAGMA user_version")[0], 5)
            txn_cols = {
                row[1] for row in db.all("PRAGMA table_info(txn)")
            }
            focus_cols = {
                row[1] for row in db.all("PRAGMA table_info(focus_session)")
            }
            self.assertTrue({"impulse_side", "impulse_text"} <= txn_cols)
            self.assertTrue({"target_ms", "remind_start", "remind_end"} <= focus_cols)
            self.assertEqual(db.get("SELECT count(*) AS n FROM txn")["n"], 1)
            self.assertEqual(db.get("SELECT count(*) AS n FROM focus_session")["n"], 1)
            self.assertEqual(
                db.get("SELECT amount_cents FROM txn WHERE id = 't1'")["amount_cents"],
                "100",
            )
            db.migrate()  # 幂等
            self.assertEqual(db.get("PRAGMA user_version")[0], 5)
            db.close()


class SoftDeleteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_rule_archive_keeps_rule_runs_and_can_restore(self):
        rule = create_rule(
            self.db, "专注一小时存十元", "focus.committed", None, "savings.deposit",
            {"centsPerHour": 1000}, NOW,
        )
        self.db.run(
            "INSERT INTO rule_run (id, rule_id, trigger_event_id, result_type, result_id, "
            "status, created_at) VALUES (?,?,?,?,?,?,?)",
            ["run1", rule.id, "evt1", "txn", "t1", "applied", NOW],
        )
        soft_delete_rule(self.db, rule.id, NOW + 1)
        self.assertEqual(list_rules(self.db, only_enabled=False), [])
        plan = plan_rule_effects(
            list_rules(self.db),
            {
                "id": "evt1",
                "type": "focus.committed",
                "at_ms": NOW,
                "focused_ms": 60 * 60_000,
            },
            None,
        )
        self.assertEqual(plan.effects, [])
        archived = list_rules(self.db, only_enabled=False, include_deleted=True)
        self.assertEqual(len(archived), 1)
        self.assertTrue(archived[0].deleted_at)
        self.assertEqual(self.db.get("SELECT count(*) AS n FROM rule_run")["n"], 1)

        restore_rule(self.db, rule.id, NOW + 2)
        restored = list_rules(self.db, only_enabled=False)
        self.assertEqual(len(restored), 1)
        self.assertFalse(restored[0].enabled)
        self.assertEqual(self.db.get("SELECT count(*) AS n FROM rule_run")["n"], 1)

    def test_habit_archive_and_restore(self):
        habit = create_habit(self.db, "晨间复盘", NOW)
        set_habit_archived(self.db, habit.id, True, NOW + 1)
        self.assertEqual(list_habits(self.db), [])
        archived = list_habits(self.db, include_archived=True)
        self.assertTrue(archived[0].archived_at)
        set_habit_archived(self.db, habit.id, False, NOW + 2)
        self.assertEqual(len(list_habits(self.db)), 1)

    def test_template_goal_and_inspiration_soft_delete_restore(self):
        self.db.run(
            "INSERT INTO template (id, name, habit_ids, created_at, updated_at) VALUES (?,?,?,?,?)",
            ["tp1", "深度工作", "[]", NOW, NOW],
        )
        self.db.run(
            "INSERT INTO savings_goal (id, name, target_cents, created_at, updated_at) "
            "VALUES (?,?,?,?,?)",
            [
                "g1",
                self.db.cipher.encrypt_text("savings_goal", "name", "旅行"),
                self.db.cipher.encrypt_int("savings_goal", "target_cents", 500000),
                NOW,
                NOW,
            ],
        )
        self.db.run(
            "INSERT INTO inspiration_saved (id, title, url, source_name, tag_ids, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            ["sv1", "一篇文章", "https://example.com/a", "少数派", "[]", NOW, NOW],
        )

        soft_delete_template(self.db, "tp1", NOW + 1)
        soft_delete_goal(self.db, "g1", NOW + 1)
        soft_delete_saved(self.db, "sv1", NOW + 1)
        self.assertEqual(list_templates(self.db), [])
        self.assertEqual(list_savings_goals(self.db), [])
        self.assertEqual(list_saved(self.db), [])
        self.assertEqual(len(list_templates(self.db, include_deleted=True)), 1)
        self.assertEqual(len(list_savings_goals(self.db, include_deleted=True)), 1)
        self.assertEqual(len(list_saved(self.db, include_deleted=True)), 1)

        restore_template(self.db, "tp1", NOW + 2)
        restore_goal(self.db, "g1", NOW + 2)
        restore_saved(self.db, "sv1", NOW + 2)
        self.assertEqual(len(list_templates(self.db)), 1)
        self.assertEqual(len(list_savings_goals(self.db)), 1)
        self.assertEqual(len(list_saved(self.db)), 1)


class ImpulsePairTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_dialog_refresh_clears_selection_and_changes_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                dialog = QuickEntryDialog(db, 480)
                first = [chip.text() for chip in dialog._tag_chips]
                dialog._tag_chips[0].click()
                self.assertEqual(dialog._impulse_side, SIDE_IMPULSE)
                dialog._refresh_pairs()
                second = [chip.text() for chip in dialog._tag_chips]
                self.assertIsNone(dialog._impulse_side)
                self.assertNotEqual(first, second)
                dialog.deleteLater()
            finally:
                db.close()

    def test_pairs_are_unique_neutral_and_rotate(self):
        thought = [pair[0] for pair in PAIRS] + [pair[1] for pair in PAIRS]
        self.assertEqual(len(thought), len(set(thought)))
        first = pick_pairs(0, 2)
        second = pick_pairs(2, 2)
        self.assertEqual(len(first), 2)
        self.assertTrue(set(first).isdisjoint(set(second)))
        for pair in PAIRS:
            self.assertTrue(pair[0] and pair[1])
        self.assertTrue(validate_choice(SIDE_IMPULSE, first[0][0], first))
        self.assertTrue(validate_choice(SIDE_CLEAR, first[0][1], first))
        self.assertFalse(validate_choice(SIDE_CLEAR, first[0][0], first))

    def test_quick_entry_persists_text_and_impulse_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                result = quick_entry(
                    db,
                    amount_cents=2800,
                    now_ms=NOW,
                    tz_offset_minutes=480,
                    impulse_side=SIDE_IMPULSE,
                    impulse_text="当时很想要，就先记下来",
                    is_impulse=True,
                )
                txn = result.txn
                self.assertTrue(txn.is_impulse)
                self.assertEqual(txn.impulse_side, SIDE_IMPULSE)
                self.assertEqual(txn.impulse_text, "当时很想要，就先记下来")
                metrics = aggregate_week(
                    {
                        "week_start": txn.local_date,
                        "transactions": [
                            {
                                "local_date": txn.local_date,
                                "type": txn.type,
                                "amount_cents": txn.amount_cents,
                                "is_impulse": txn.is_impulse,
                            }
                        ],
                    }
                )
                self.assertEqual(metrics.impulse_count, 1)
            finally:
                db.close()


class FocusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = make_db(Path(self.tmp.name))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_suggestions_are_rule_based_and_adoptable(self):
        habits = [SimpleNamespace(id="h1", name="阅读", target_per_week=6)]
        morning = 1_796_000_000_000  # 由时区偏移决定当地 09:00 左右
        suggestions = build_suggestions(morning, 480, [], habits)
        self.assertEqual(len(suggestions), 3)
        self.assertEqual(suggestions[0].kind, "duration")
        self.assertIn("专注", suggestions[0].label)
        self.assertEqual(suggestions[2].habit_id, "h1")
        self.assertTrue(suggestions[0].minutes in (25, 30, 45))

    def test_focus_reminders_write_inbox_once(self):
        window = MainWindow(self.db, load_settings(self.db), Path(self.tmp.name), "test")
        try:
            session = create_session(
                {
                    "id": "fs1",
                    "now_ms": window.now_ms() - 11 * 60_000,
                    "elapsed_ms": 0,
                    "target_ms": 10 * 60_000,
                    "remind_start": True,
                    "remind_end": True,
                }
            )
            insert_session(self.db, session)
            window.check_focus_reminders()
            reminders = list_reminders(self.db)
            kinds = sorted(item.kind for item in reminders)
            self.assertEqual(kinds, ["focus.start", "focus.target"])
            window.check_focus_reminders()
            self.assertEqual(len(list_reminders(self.db)), 2)
            self.assertIn("收件箱", window.statusBar().currentMessage() or "")
        finally:
            window.close()
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
