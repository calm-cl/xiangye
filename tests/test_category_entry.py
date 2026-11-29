"""内置分类树、两级记账、金额速选/微调、周报大类聚合与导出的覆盖。"""

import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from xiangye.core.amount_entry import apply_yuan_delta, recent_amount_cents  # noqa: E402
from xiangye.core.categories import (  # noqa: E402
    LEAVES,
    QUICK_YUAN,
    sort_leaves,
    top_category,
    top_or_other,
)
from xiangye.core.report.weekly import aggregate_week  # noqa: E402
from xiangye.data.crypto import FieldCipher  # noqa: E402
from xiangye.data.db import Database  # noqa: E402
from xiangye.data.export.bundle import build_export_bundle  # noqa: E402
from xiangye.data.repositories.ledger import insert_txn, list_recent_txns  # noqa: E402
from xiangye.data.services.category_usage import (  # noqa: E402
    load_category_usage,
    record_category_usage,
)
from xiangye.data.services.entry import quick_entry  # noqa: E402
from xiangye.ui.dialogs import QuickEntryDialog  # noqa: E402

KEY = b"k" * 32
NOW = 1_796_000_000_000
TODAY = "2026-11-29"


def make_db(root: Path) -> Database:
    db = Database(str(root / "xiangye.db"))
    db.migrate()
    db.cipher = FieldCipher(KEY)
    return db


class CategoryTreeTest(unittest.TestCase):
    def test_leaf_maps_to_parent(self):
        self.assertEqual(top_category("food.snack"), ("food", "食品"))
        self.assertEqual(top_category("fun.game"), ("fun", "娱乐"))
        self.assertEqual(top_category("study.book"), ("study", "学习"))

    def test_legacy_and_unknown_ids_fall_back_to_other(self):
        for old in ("c-food", "tag-x", "", None, "snack"):
            self.assertIsNone(top_category(old))
            self.assertEqual(top_or_other(old), ("other", "其他"))

    def test_all_leaf_ids_are_hierarchical_and_unique(self):
        leaf_ids = [leaf_id for leaves in LEAVES.values() for leaf_id, _ in leaves]
        self.assertEqual(len(leaf_ids), len(set(leaf_ids)))
        for leaf_id in leaf_ids:
            self.assertIn(".", leaf_id)
            self.assertIsNotNone(top_category(leaf_id))

    def test_sort_leaves_recent_then_frequent(self):
        top_id = "food"
        default_ids = [leaf_id for leaf_id, _ in sort_leaves(top_id)]
        self.assertEqual(default_ids[0], "food.meal")
        usage = {
            "food.fruit": {"count": 1, "last_used_ms": 300},
            "food.snack": {"count": 9, "last_used_ms": 100},
            "food.drink": {"count": 2, "last_used_ms": 200},
        }
        ordered = [leaf_id for leaf_id, _ in sort_leaves(top_id, usage)]
        self.assertEqual(ordered[:3], ["food.fruit", "food.drink", "food.snack"])
        self.assertEqual(ordered[-1], "food.meal")


class AmountEntryTest(unittest.TestCase):
    def test_adjust_integer_yuan(self):
        self.assertEqual(apply_yuan_delta("20", 10), "30.00")
        self.assertEqual(apply_yuan_delta("20", 1), "21.00")
        self.assertEqual(apply_yuan_delta("20", -1), "19.00")

    def test_adjust_never_negative(self):
        self.assertEqual(apply_yuan_delta("0", -1), "0.00")
        self.assertEqual(apply_yuan_delta("0.50", -1), "0.00")
        self.assertEqual(apply_yuan_delta("", -10), "0.00")

    def test_adjust_keeps_two_decimals(self):
        self.assertEqual(apply_yuan_delta("18.50", 1), "19.50")
        self.assertEqual(apply_yuan_delta("18.55", 1), "19.55")
        self.assertEqual(apply_yuan_delta("0.01", -1), "0.00")

    def test_recent_amounts_dedupe_and_exclude_quick_picks(self):
        quick = [value * 100 for value in QUICK_YUAN]
        values = [1850, 2000, 1850, 400, 1000, 3100, 3100]
        self.assertEqual(recent_amount_cents(values, quick, 3), [1850, 400, 3100])


class CategoryCompatibilityTest(unittest.TestCase):
    def test_old_category_is_read_back_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                insert_txn(
                    db,
                    {
                        "amount_cents": 1800,
                        "type": "expense",
                        "category_id": "c-food",
                        "category_name": "餐饮",
                        "local_date": TODAY,
                        "now_ms": NOW,
                    },
                )
                txn = list_recent_txns(db, 1)[0]
                self.assertEqual(txn.category_id, "c-food")
                self.assertEqual(txn.category_name, "餐饮")
                self.assertEqual(txn.amount_cents, 1800)
            finally:
                db.close()

    def test_usage_is_local_meta_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                record_category_usage(db, "food.snack", NOW)
                record_category_usage(db, "food.snack", NOW + 1)
                usage = load_category_usage(db)
                self.assertEqual(usage["food.snack"]["count"], 2)
                self.assertEqual(usage["food.snack"]["last_used_ms"], NOW + 1)
                self.assertEqual(db.get_meta("category_usage") is not None, True)
            finally:
                db.close()


class QuickEntryDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_quick_amount_adjust_and_two_level_category_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                dialog = QuickEntryDialog(db, 480)
                dialog._set_amount("20")
                dialog._apply_delta(10)
                dialog._apply_delta(1)
                self.assertEqual(dialog.amount.text(), "31.00")

                snack = next(
                    chip
                    for chip in dialog._leaf_chips
                    if chip.property("category_id") == "food.snack"
                )
                snack.click()
                dialog._save()

                txn = list_recent_txns(db, 1)[0]
                self.assertEqual(txn.amount_cents, 3100)
                self.assertEqual(txn.category_id, "food.snack")
                self.assertEqual(txn.category_name, "零食")
                self.assertEqual(load_category_usage(db)["food.snack"]["count"], 1)
            finally:
                db.close()

    def test_negative_adjust_keeps_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                dialog = QuickEntryDialog(db, 480)
                dialog._set_amount("0")
                dialog._apply_delta(-1)
                self.assertEqual(dialog.amount.text(), "0.00")
                dialog.close()
            finally:
                db.close()


class WeeklyCategoryAggregationTest(unittest.TestCase):
    def test_expenses_group_by_parent_and_legacy_falls_into_other(self):
        input_data = {
            "week_start": "2026-11-16",
            "transactions": [
                {"local_date": "2026-11-17", "amount_cents": 1000, "type": "expense", "category_id": "food.snack"},
                {"local_date": "2026-11-17", "amount_cents": 2000, "type": "expense", "category_id": "food.meal"},
                {"local_date": "2026-11-18", "amount_cents": 500, "type": "expense", "category_id": "c-food"},
            ],
        }
        metrics = aggregate_week(input_data)
        self.assertEqual(metrics.spend_cents, 3500)
        names = [item["category_name"] for item in metrics.categories]
        self.assertEqual(names, ["食品", "其他"])
        self.assertEqual(metrics.categories[0]["cents"], 3000)
        self.assertEqual(metrics.categories[1]["cents"], 500)
        self.assertEqual(metrics.categories[0]["share"], 0.857)


class ExportCategoryColumnTest(unittest.TestCase):
    def test_export_adds_top_columns_and_legacy_rows_stay_blank(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                insert_txn(
                    db,
                    {
                        "amount_cents": 1200,
                        "type": "expense",
                        "category_id": "food.snack",
                        "category_name": "零食",
                        "local_date": TODAY,
                        "now_ms": NOW,
                    },
                )
                insert_txn(
                    db,
                    {
                        "amount_cents": 800,
                        "type": "expense",
                        "category_id": "c-food",
                        "category_name": "餐饮",
                        "local_date": TODAY,
                        "now_ms": NOW + 1,
                    },
                )
                bundle = build_export_bundle(db, NOW + 2)
                rows = json.loads(bundle["files"]["full.json"])["transactions"]
                by_id = {row["category_id"]: row for row in rows}
                self.assertEqual(by_id["food.snack"]["category_top_id"], "food")
                self.assertEqual(by_id["food.snack"]["category_top_name"], "食品")
                self.assertIsNone(by_id["c-food"]["category_top_id"])
                self.assertIsNone(by_id["c-food"]["category_top_name"])

                text = bundle["files"]["transactions.csv"].lstrip("\ufeff")
                parsed = list(csv.DictReader(io.StringIO(text)))
                self.assertIn("category_top_id", parsed[0])
                csv_by_id = {row["category_id"]: row for row in parsed}
                self.assertEqual(csv_by_id["food.snack"]["category_top_name"], "食品")
                self.assertEqual(csv_by_id["c-food"]["category_top_name"], "")
            finally:
                db.close()

    def test_quick_entry_saves_new_leaf_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = make_db(Path(tmp))
            try:
                result = quick_entry(
                    db,
                    amount_cents=1850,
                    now_ms=NOW,
                    tz_offset_minutes=480,
                    category_id="food.snack",
                    category_name="零食",
                    is_impulse=False,
                    impulse_side=None,
                    impulse_text=None,
                )
                self.assertEqual(result.txn.category_id, "food.snack")
                self.assertEqual(result.txn.category_name, "零食")
                self.assertEqual(result.txn.amount_cents, 1850)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
