"""状态机、结算、孤儿恢复与双时钟（T12 及其余边界）。"""

import unittest

from xiangye.core.timer.dual_clock import evaluate_dual_clock
from xiangye.core.timer.focus_machine import (
    FocusTransitionError,
    apply_focus_event,
    create_session,
)
from xiangye.core.timer.recover_session import recover_session
from xiangye.core.timer.settle import plan_settlement

MIN = 60_000


def start_at(now_ms: int):
    return create_session(
        {"id": "s1", "now_ms": now_ms, "elapsed_ms": 1000, "template_id": "t1", "habit_id": "h1"}
    )


class FocusMachineTest(unittest.TestCase):
    def test_happy_path(self):
        s = start_at(0)
        self.assertEqual(s.state, "running")

        s = apply_focus_event(s, {"type": "PAUSE", "at_ms": 10 * MIN})
        self.assertEqual(s.state, "paused")
        self.assertEqual(len(s.paused_intervals), 1)
        self.assertIsNone(s.paused_intervals[0].end_ms)

        s = apply_focus_event(s, {"type": "RESUME", "at_ms": 15 * MIN})
        self.assertEqual(s.state, "running")
        self.assertEqual(s.paused_intervals[0].end_ms, 15 * MIN)

        s = apply_focus_event(s, {"type": "REQUEST_END", "at_ms": 60 * MIN})
        self.assertEqual(s.state, "settling")
        self.assertEqual(s.end_ms, 60 * MIN)

        plan = plan_settlement(s, 60 * MIN)
        self.assertEqual(plan.focused_ms, 55 * MIN)

        s = apply_focus_event(
            s,
            {
                "type": "COMMIT",
                "end_ms": plan.end_ms,
                "focused_ms": plan.focused_ms,
                "clock_anomaly": plan.clock_anomaly,
            },
        )
        self.assertEqual(s.state, "committed")
        self.assertEqual(s.focused_ms, 55 * MIN)

    def test_illegal_pause_twice(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "PAUSE", "at_ms": MIN})
        with self.assertRaises(FocusTransitionError):
            apply_focus_event(s, {"type": "PAUSE", "at_ms": 2 * MIN})

    def test_illegal_commit_after_commit(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "REQUEST_END", "at_ms": 30 * MIN})
        s = apply_focus_event(s, {"type": "COMMIT", "end_ms": 30 * MIN, "focused_ms": 30 * MIN})
        with self.assertRaises(FocusTransitionError):
            apply_focus_event(s, {"type": "COMMIT", "end_ms": 30 * MIN, "focused_ms": 30 * MIN})

    def test_end_while_paused_closes_interval(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "PAUSE", "at_ms": 20 * MIN})
        s = apply_focus_event(s, {"type": "REQUEST_END", "at_ms": 50 * MIN})
        self.assertEqual(len(s.paused_intervals), 1)
        self.assertEqual((s.paused_intervals[0].start_ms, s.paused_intervals[0].end_ms), (20 * MIN, 50 * MIN))
        self.assertEqual(plan_settlement(s, 50 * MIN).focused_ms, 20 * MIN)

    def test_t12_settlement_idempotent(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "TOUCH", "at_ms": 25 * MIN})
        a = plan_settlement(s, 60 * MIN)
        b = plan_settlement(s, 60 * MIN)
        self.assertEqual(a, b)
        self.assertEqual(a.focused_ms, 60 * MIN)

    def test_shorten_end_never_exceeds_span(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "TOUCH", "at_ms": 50 * MIN})
        plan = plan_settlement(s, 30 * MIN)
        self.assertEqual(plan.end_ms, 30 * MIN)
        self.assertEqual(plan.focused_ms, 30 * MIN)
        self.assertTrue(plan.clock_anomaly)

    def test_max_observed_prevents_regression(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "TOUCH", "at_ms": 45 * MIN})
        plan = plan_settlement(s, 20 * MIN)
        self.assertEqual(plan.focused_ms, 20 * MIN)
        self.assertTrue(plan.clock_anomaly)
        self.assertGreaterEqual(plan.focused_ms, 0)

    def test_orphan_running_becomes_pending_review(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "TOUCH", "at_ms": 30 * MIN})
        result = recover_session(s, 90 * MIN, lambda ms: str(ms))
        self.assertEqual(result.action, "pending_review")
        self.assertEqual(result.session.state, "pendingReview")
        self.assertEqual(result.session.end_ms, 30 * MIN)
        self.assertEqual(result.session.focused_ms, 30 * MIN)
        self.assertIsNotNone(result.notice)
        self.assertIn(str(30 * MIN), result.notice)

    def test_orphan_paused_closes_silently(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "PAUSE", "at_ms": 10 * MIN})
        s = apply_focus_event(s, {"type": "TOUCH", "at_ms": 12 * MIN})
        result = recover_session(s, 60 * MIN)
        self.assertEqual(result.action, "closed_pause")
        self.assertEqual(result.session.state, "paused")
        self.assertEqual(result.session.paused_intervals[0].end_ms, 12 * MIN)
        self.assertEqual(result.session.focused_ms, 10 * MIN)

    def test_orphan_never_auto_commits(self):
        s = start_at(0)
        s = apply_focus_event(s, {"type": "TOUCH", "at_ms": 30 * MIN})
        result = recover_session(s, 120 * MIN)
        self.assertNotEqual(result.session.state, "committed")


class DualClockTest(unittest.TestCase):
    def test_normal(self):
        r = evaluate_dual_clock({"wall_delta_ms": 600_000, "elapsed_delta_ms": 600_500})
        self.assertEqual(r.verdict, "normal")
        self.assertFalse(r.clock_anomaly)

    def test_clock_moved_forward_takes_smaller(self):
        r = evaluate_dual_clock({"wall_delta_ms": 60 * MIN + 600_000, "elapsed_delta_ms": 600_000})
        self.assertEqual(r.verdict, "clock_changed")
        self.assertEqual(r.effective_delta_ms, 600_000)
        self.assertTrue(r.clock_anomaly)

    def test_reboot_uses_wall_clock(self):
        r = evaluate_dual_clock(
            {"wall_delta_ms": 600_000, "elapsed_delta_ms": -5, "reboot_detected": True}
        )
        self.assertEqual(r.verdict, "reboot")
        self.assertEqual(r.effective_delta_ms, 600_000)

    def test_uncertain_beyond_24h(self):
        r = evaluate_dual_clock({"wall_delta_ms": 48 * 3_600_000, "elapsed_delta_ms": 3_600_000})
        self.assertEqual(r.verdict, "uncertain")
        self.assertEqual(r.effective_delta_ms, 3_600_000)

    def test_nan_input_does_not_raise(self):
        r = evaluate_dual_clock({"wall_delta_ms": float("nan"), "elapsed_delta_ms": 1000})
        self.assertEqual(r.verdict, "uncertain")
        self.assertGreaterEqual(r.effective_delta_ms, 0)


if __name__ == "__main__":
    unittest.main()
