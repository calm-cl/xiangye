"""闭环：建模板 → 打卡 → 专注 → 结算 → 自动记账 → 周报 → 导出。

使用真实 sqlite3 与真实加密（内存库），不 mock 任何 IO。
"""

import io
import json
import os
import unittest
import zipfile

from xiangye.core.dates import local_date_of, week_start_of
from xiangye.core.money import format_cents
from xiangye.core.timer.focus_machine import apply_focus_event, create_session
from xiangye.data.crypto import CryptoError, FieldCipher
from xiangye.data.db import Database
from xiangye.data.export.bundle import build_export_bundle
from xiangye.data.ids import new_id
from xiangye.data.repositories.habits import get_savings_goal, list_habits, list_savings_goals
from xiangye.data.repositories.ledger import list_rules, list_txns, time_asset_balance
from xiangye.data.repositories.sessions import insert_session, preview_focused_ms, save_session
from xiangye.data.services.entry import checkin_habit, quick_entry, undo_quick_entry
from xiangye.data.services.report import load_weekly_report
from xiangye.data.services.seed import seed_preset_template
from xiangye.data.services.settle import settle_focus_session, undo_settlement

MIN = 60_000
TZ = 480


def make_db():
    key = os.urandom(32)
    db = Database(":memory:", cipher=FieldCipher(key))
    db.migrate()
    return db, key


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.db, self.key = make_db()
        self.now = 1_763_600_000_000  # 2025-11-20 前后，具体日期由 local_date_of 决定
        self.template_id = seed_preset_template(self.db, self.now, "exam")
        self.habits = list_habits(self.db)
        self.rules = list_rules(self.db)
        self.today = local_date_of(self.now, TZ)

    def test_seed_creates_template_habits_goal_rules(self):
        self.assertEqual(len(self.habits), 3)
        self.assertEqual(len(self.rules), 4)
        self.assertEqual(len(list_savings_goals(self.db)), 1)

    def test_checkin_idempotent_and_triggers_rule_once(self):
        habit_id = self.habits[0].id
        first = checkin_habit(
            self.db, habit_id, self.today, self.now, self.rules, rates=self._rates()
        )
        self.assertTrue(first.created)
        self.assertEqual(len(first.effects), 1)

        second = checkin_habit(
            self.db, habit_id, self.today, self.now, self.rules, rates=self._rates()
        )
        self.assertFalse(second.created)
        self.assertEqual(second.effects, [])

        txns = list_txns(self.db, self.today, self.today)
        self.assertEqual(len(txns), 1)
        self.assertEqual(txns[0].type, "zero")

    def _rates(self):
        from xiangye.core.config.rates import DEFAULT_RATES

        return DEFAULT_RATES

    def test_focus_session_settle_and_undo(self):
        start = self.now - 52 * MIN
        session = create_session(
            {
                "id": new_id("fs", start),
                "now_ms": start,
                "elapsed_ms": 1000,
                "template_id": self.template_id,
                "habit_id": self.habits[0].id,
            }
        )
        insert_session(self.db, session)

        session = apply_focus_event(session, {"type": "PAUSE", "at_ms": start + 10 * MIN})
        session = apply_focus_event(session, {"type": "RESUME", "at_ms": start + 15 * MIN})
        session = apply_focus_event(session, {"type": "REQUEST_END", "at_ms": start + 52 * MIN})
        save_session(self.db, session)

        self.assertEqual(preview_focused_ms(session, start + 52 * MIN), 47 * MIN)

        result = settle_focus_session(
            self.db,
            session_id=session.id,
            end_ms=start + 52 * MIN,
            now_ms=self.now,
            tz_offset_minutes=TZ,
            rules=self.rules,
            rates=self._rates(),
            tag_ids=["tag-flow"],
        )
        self.assertFalse(result.already_committed)
        self.assertEqual(result.focused_ms, 47 * MIN)
        self.assertEqual(len(result.effects), 3)

        # 时间资产 47 分钟；储蓄 392 分；零支出流水 1 条
        self.assertEqual(time_asset_balance(self.db), 47 * MIN)
        txns = list_txns(self.db, local_date_of(start + 52 * MIN, TZ), local_date_of(start + 52 * MIN, TZ))
        savings = [t for t in txns if t.type == "savings"]
        zero = [t for t in txns if t.type == "zero"]
        self.assertEqual(len(savings), 1)
        self.assertEqual(savings[0].amount_cents, 392)
        self.assertEqual(len(zero), 1)
        goal = get_savings_goal(self.db, savings[0].goal_id)
        self.assertIsNotNone(goal)

        # 重复结算幂等
        again = settle_focus_session(
            self.db, session.id, start + 52 * MIN, self.now, TZ, self.rules, self._rates()
        )
        self.assertTrue(again.already_committed)
        self.assertEqual(time_asset_balance(self.db), 47 * MIN)

        # 撤销派生账务：时间资产归零，流水软删
        reversed_count = undo_settlement(self.db, session.id, self.now + 1000)
        self.assertEqual(reversed_count, 3)
        self.assertEqual(time_asset_balance(self.db), 0)
        self.assertEqual(list_txns(self.db, local_date_of(start + 52 * MIN, TZ), local_date_of(start + 52 * MIN, TZ)), [])

    def test_quick_entry_and_undo(self):
        result = quick_entry(
            self.db,
            amount_cents=1850,
            now_ms=self.now,
            tz_offset_minutes=TZ,
            category_id="c-food",
            category_name="餐饮",
        )
        self.assertEqual(result.txn.amount_cents, 1850)
        self.assertEqual(result.txn.type, "expense")
        self.assertEqual(len(list_txns(self.db, self.today, self.today)), 1)

        undo_quick_entry(self.db, result.txn.id, self.now + 1000)
        self.assertEqual(list_txns(self.db, self.today, self.today), [])

    def test_weekly_report_reads_real_data(self):
        quick_entry(self.db, 3200, self.now, TZ, category_id="c-food", category_name="餐饮")
        week = week_start_of(self.today)
        report = load_weekly_report(self.db, week, TZ)
        self.assertEqual(report.metrics.spend_cents, 3200)
        self.assertTrue(any("支出" in line for line in report.narrative))

    def test_export_bundle_has_all_files_and_opens(self):
        quick_entry(self.db, 1850, self.now, TZ, category_id="c-food", category_name="餐饮")
        bundle = build_export_bundle(self.db, self.now)
        self.assertEqual(len(bundle["files"]), 14)
        self.assertIn("transactions.csv", bundle["files"])
        self.assertIn("inspirations_saved.csv", bundle["files"])
        self.assertIn("inspiration_tasks.csv", bundle["files"])
        self.assertNotIn("inspiration_item.csv", bundle["files"])
        self.assertIn("full.json", bundle["files"])

        payload = json.loads(bundle["files"]["full.json"])
        self.assertEqual(payload["transactions"][0]["amount_cents"], 1850)
        self.assertIn("18.50", bundle["files"]["transactions.csv"])

        with zipfile.ZipFile(io.BytesIO(bundle["zip_bytes"])) as archive:
            self.assertEqual(len(archive.namelist()), 14)
            content = archive.read("transactions.csv").decode("utf-8-sig")
            self.assertIn("18.50", content)

    def test_amounts_encrypted_at_rest(self):
        quick_entry(self.db, 1850, self.now, TZ, category_name="餐饮", remark="和朋友吃饭")
        row = self.db.get("SELECT amount_cents, category_name, remark FROM txn LIMIT 1")
        self.assertTrue(row["amount_cents"].startswith("v1."))
        self.assertNotEqual(row["amount_cents"], "1850")
        self.assertNotIn("餐饮", row["category_name"])
        self.assertNotIn("和朋友吃饭", row["remark"])

        with self.assertRaises(CryptoError):
            FieldCipher(os.urandom(32)).decrypt_int("txn", "amount_cents", row["amount_cents"])

    def test_display_helpers(self):
        self.assertEqual(format_cents(392), "¥3.92")


if __name__ == "__main__":
    unittest.main()
