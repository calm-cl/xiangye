import unittest

from xiangye.core.report.weekly import aggregate_week, build_weekly_report, week_range_of

WEEK_START = "2026-11-16"

INPUT = {
    "week_start": WEEK_START,
    "sessions": [
        {"local_date": "2026-11-16", "focused_ms": 45 * 60_000},
        {"local_date": "2026-11-19", "focused_ms": 125 * 60_000},
        {"local_date": "2026-11-22", "focused_ms": 25 * 60_000},
    ],
    "checkins": [
        {"habit_id": "h1", "local_date": "2026-11-16", "status": "done"},
        {"habit_id": "h1", "local_date": "2026-11-17", "status": "done"},
        {"habit_id": "h2", "local_date": "2026-11-18", "status": "done"},
        {"habit_id": "h1", "local_date": "2026-11-19", "status": "skipped"},
    ],
    "transactions": [
        {
            "local_date": "2026-11-17",
            "amount_cents": 1_800,
            "category_id": "food.meal",
            "category_name": "正餐",
            "type": "expense",
            "is_impulse": False,
        },
        {
            "local_date": "2026-11-18",
            "amount_cents": 4_600,
            "category_id": "fun.game",
            "category_name": "游戏",
            "type": "expense",
            "is_impulse": True,
        },
        {
            "local_date": "2026-11-19",
            "amount_cents": 390,
            "category_id": None,
            "category_name": "储蓄",
            "type": "savings",
            "is_impulse": False,
        },
        {
            "local_date": "2026-11-20",
            "amount_cents": 0,
            "category_id": None,
            "category_name": "零支出",
            "type": "zero",
            "is_impulse": False,
        },
    ],
    "habit_targets": [
        {"habit_id": "h1", "cadence": "daily", "target_per_week": 7},
        {"habit_id": "h2", "cadence": "weekly", "target_per_week": 3},
    ],
    "budget_limit_cents": 60_000,
}


class WeeklyReportTest(unittest.TestCase):
    def test_aggregate(self):
        m = aggregate_week(INPUT)
        self.assertEqual(m.focused_ms, 195 * 60_000)
        self.assertEqual(m.daily_focused_ms[0], 45 * 60_000)
        self.assertEqual(m.daily_focused_ms[3], 125 * 60_000)
        self.assertEqual(m.daily_focused_ms[6], 25 * 60_000)
        self.assertEqual(m.peak_day_index, 3)
        self.assertEqual(m.checkin_done, 3)
        self.assertEqual(m.checkin_expected, 10)
        self.assertEqual(round(m.checkin_rate * 100), 30)
        self.assertEqual(m.spend_cents, 6_400)
        self.assertEqual(m.impulse_count, 1)
        self.assertEqual(m.impulse_cents, 4_600)
        self.assertEqual(m.savings_cents, 390)
        self.assertEqual(m.categories[0]["category_name"], "娱乐")
        self.assertEqual(m.categories[0]["share"], 0.719)
        self.assertEqual(m.budget_used_ratio, 0.11)

    def test_cross_week_ignored(self):
        m = aggregate_week(
            {
                **INPUT,
                "transactions": [
                    {
                        "local_date": "2026-11-23",
                        "amount_cents": 9_999,
                        "category_id": "c1",
                        "category_name": "餐饮",
                        "type": "expense",
                        "is_impulse": False,
                    }
                ],
            }
        )
        self.assertEqual(m.spend_cents, 0)

    def test_narrative_rules(self):
        report = build_weekly_report(INPUT)
        self.assertGreaterEqual(len(report.narrative), 3)
        self.assertIn("3h15m", report.narrative[0])
        self.assertEqual(len(report.suggestions), 3)
        self.assertTrue(all(isinstance(line, str) and line for line in report.narrative))

    def test_empty_week_neutral(self):
        report = build_weekly_report(
            {
                "week_start": WEEK_START,
                "sessions": [],
                "checkins": [],
                "transactions": [],
                "habit_targets": [],
            }
        )
        self.assertIn("没有关系", report.narrative[0])
        joined = "".join(report.narrative)
        for banned in ("失败", "落后", "退步"):
            self.assertNotIn(banned, joined)

    def test_week_range(self):
        self.assertEqual(week_range_of("2026-11-20"), {"start": "2026-11-16", "end": "2026-11-22"})
        self.assertEqual(week_range_of("2026-11-16"), {"start": "2026-11-16", "end": "2026-11-22"})


if __name__ == "__main__":
    unittest.main()
