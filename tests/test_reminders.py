import unittest

from xiangye.core.reminders.sweep import SweepInput, group_by_severity, sweep_reminders


def base_input(**overrides):
    data = dict(
        today="2026-11-20",
        habits=[
            {
                "id": "h1",
                "name": "背单词",
                "cadence": "daily",
                "target_per_week": 7,
                "created_at_local_date": "2026-11-01",
            }
        ],
        checkins=[
            {"habit_id": "h1", "local_date": "2026-11-15", "status": "done"},
            {"habit_id": "h1", "local_date": "2026-11-16", "status": "done"},
        ],
    )
    data.update(overrides)
    return SweepInput(**data)


class SweepTest(unittest.TestCase):
    def test_streak_broken_three_days_high_and_neutral(self):
        drafts = sweep_reminders(base_input())
        self.assertEqual(len(drafts), 1)
        draft = drafts[0]
        self.assertEqual(draft.kind, "streak_broken")
        self.assertEqual(draft.severity, "high")
        self.assertIn("连续 3 天未打卡", draft.title)
        self.assertIn("历史记录不受影响", draft.body)
        joined = draft.title + draft.body
        for banned in ("失败", "又断", "坚持", "补签"):
            self.assertNotIn(banned, joined)

    def test_checked_in_yesterday_no_draft(self):
        drafts = sweep_reminders(
            base_input(checkins=[{"habit_id": "h1", "local_date": "2026-11-19", "status": "done"}])
        )
        self.assertEqual(len(drafts), 0)

    def test_budget_82_percent(self):
        drafts = sweep_reminders(
            base_input(
                checkins=[{"habit_id": "h1", "local_date": "2026-11-19", "status": "done"}],
                budget={
                    "label": "餐饮",
                    "period_start": "2026-11-16",
                    "period_end": "2026-11-22",
                    "limit_cents": 60_000,
                    "spent_cents": 49_200,
                },
            )
        )
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].kind, "budget_over")
        self.assertEqual(drafts[0].severity, "normal")
        self.assertIn("82%", drafts[0].title)
        self.assertIn("¥108.00", drafts[0].body)

    def test_budget_over_high(self):
        drafts = sweep_reminders(
            base_input(
                checkins=[{"habit_id": "h1", "local_date": "2026-11-19", "status": "done"}],
                budget={
                    "label": "餐饮",
                    "period_start": "2026-11-16",
                    "period_end": "2026-11-22",
                    "limit_cents": 60_000,
                    "spent_cents": 63_000,
                },
            )
        )
        self.assertEqual(drafts[0].severity, "high")
        self.assertIn("超出 ¥30.00", drafts[0].body)

    def test_focus_behind_schedule(self):
        drafts = sweep_reminders(
            base_input(
                checkins=[{"habit_id": "h1", "local_date": "2026-11-19", "status": "done"}],
                focus_goal={
                    "week_start": "2026-11-16",
                    "today": "2026-11-20",
                    "goal_ms": 9 * 3_600_000,
                    "focused_ms": 3 * 3_600_000,
                },
            )
        )
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].kind, "focus_goal_missed")
        self.assertIn("按自己的节奏来", drafts[0].body)

    def test_repeat_sweep_stable_key(self):
        a = sweep_reminders(base_input())
        b = sweep_reminders(base_input())
        self.assertEqual(a, b)
        self.assertEqual(a[0].key, "streak_broken:h1:2026-11-16")

    def test_group_three_buckets(self):
        groups = group_by_severity(
            [{"severity": "high"}, {"severity": "normal"}, {"severity": "low"}]
        )
        self.assertEqual(len(groups["actionable"]), 1)
        self.assertEqual(len(groups["this_week"]), 1)
        self.assertEqual(len(groups["later"]), 1)


if __name__ == "__main__":
    unittest.main()
