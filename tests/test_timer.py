"""§5 计时用例 T1–T11 与归一化测试。

语义参考（权威）：growth-app-mvp/src/core/timer/ 下的 TS 实现与用例。
"""

import unittest

from xiangye.core.timer.compute_focused_ms import compute_focused_ms
from xiangye.core.timer.merge_intervals import normalize_intervals
from xiangye.core.types import PauseInterval

MIN = 60_000


class ComputeFocusedMsTest(unittest.TestCase):
    def test_t1_no_pause(self):
        self.assertEqual(compute_focused_ms(0, [], 60 * MIN), 3_600_000)

    def test_t2_single_pause(self):
        paused = [PauseInterval(20 * MIN, 25 * MIN)]
        self.assertEqual(compute_focused_ms(0, paused, 60 * MIN), 55 * MIN)

    def test_t3_adjacent_equals_merged(self):
        adjacent = [PauseInterval(10 * MIN, 12 * MIN), PauseInterval(12 * MIN, 15 * MIN)]
        merged = [PauseInterval(10 * MIN, 15 * MIN)]
        self.assertEqual(
            compute_focused_ms(0, adjacent, 60 * MIN),
            compute_focused_ms(0, merged, 60 * MIN),
        )

    def test_t4_overlap_counted_once(self):
        overlapped = [
            PauseInterval(5 * MIN, 20 * MIN),
            PauseInterval(10 * MIN, 25 * MIN),
            PauseInterval(15 * MIN, 22 * MIN),
        ]
        self.assertEqual(compute_focused_ms(0, overlapped, 60 * MIN), 40 * MIN)

    def test_t5_open_interval_counts_to_now_non_negative(self):
        opened = [PauseInterval(10 * MIN, None)]
        self.assertEqual(compute_focused_ms(0, opened, 30 * MIN), 10 * MIN)
        self.assertEqual(compute_focused_ms(0, opened, 9 * MIN), 9 * MIN)

    def test_t6_interval_before_start_is_clipped(self):
        before_start = [PauseInterval(-10 * MIN, 5 * MIN)]
        self.assertEqual(compute_focused_ms(0, before_start, 30 * MIN), 25 * MIN)
        self.assertGreaterEqual(compute_focused_ms(0, before_start, 30 * MIN), 0)

    def test_t7_clock_rollback_before_start_returns_zero(self):
        self.assertEqual(compute_focused_ms(10 * MIN, [], 5 * MIN), 0)
        self.assertEqual(compute_focused_ms(10 * MIN, [PauseInterval(12 * MIN, None)], 5 * MIN), 0)

    def test_t8_order_independent(self):
        ordered = [
            PauseInterval(1 * MIN, 2 * MIN),
            PauseInterval(20 * MIN, 21 * MIN),
            PauseInterval(40 * MIN, 43 * MIN),
        ]
        shuffled = [ordered[2], ordered[0], ordered[1]]
        self.assertEqual(
            compute_focused_ms(0, ordered, 60 * MIN),
            compute_focused_ms(0, shuffled, 60 * MIN),
        )

    def test_t9_restore_from_background_error_within_one_second(self):
        start_ms = 1_700_000_000_000
        hidden_at = start_ms + 10 * MIN
        self.assertEqual(compute_focused_ms(start_ms, [], hidden_at), 10 * MIN)

        resumed_at = start_ms + 15 * MIN
        after_resume = compute_focused_ms(start_ms, [], resumed_at)
        truth = 15 * MIN
        self.assertLessEqual(abs(after_resume - truth), 1000)

    def test_t10_thirty_minute_pause_excluded(self):
        paused = [PauseInterval(10 * MIN, 40 * MIN)]
        self.assertEqual(compute_focused_ms(0, paused, 60 * MIN), 30 * MIN)

    def test_t10b_nested_pause_not_double_counted(self):
        paused = [PauseInterval(10 * MIN, 40 * MIN), PauseInterval(20 * MIN, 45 * MIN)]
        self.assertEqual(compute_focused_ms(0, paused, 60 * MIN), 25 * MIN)

    def test_t11_property_ten_thousand_random_intervals(self):
        seed = 20261120
        state = {"value": seed}

        def rand():
            state["value"] = (state["value"] * 1_103_515_245 + 12_345) % 2_147_483_648
            return state["value"] / 2_147_483_648

        for i in range(10_000):
            span = int(rand() * 8 * 3_600_000) + 1
            count = int(rand() * 6)
            intervals = []
            for _ in range(count):
                start = int(rand() * span)
                length = int(rand() * span * 0.4)
                closed = rand() > 0.2
                intervals.append(PauseInterval(start, start + length if closed else None))

            now_ms = span
            value = compute_focused_ms(0, intervals, now_ms)
            self.assertGreaterEqual(value, 0, f"case {i}: 不得为负")
            self.assertLessEqual(value, span, f"case {i}: 不得超过总跨度")

            shuffled = list(intervals)
            for k in range(len(shuffled) - 1, 0, -1):
                j = int(rand() * (k + 1))
                shuffled[k], shuffled[j] = shuffled[j], shuffled[k]
            self.assertEqual(compute_focused_ms(0, shuffled, now_ms), value, "顺序无关")

            duplicated = intervals + intervals
            self.assertEqual(compute_focused_ms(0, duplicated, now_ms), value, "重复不重复扣")

            split = []
            for iv in intervals:
                if iv.end_ms is None:
                    split.append(iv)
                else:
                    mid = (iv.start_ms + iv.end_ms) // 2
                    split.append(PauseInterval(iv.start_ms, mid))
                    split.append(PauseInterval(mid, iv.end_ms))
            self.assertEqual(compute_focused_ms(0, split, now_ms), value, "拆分等价")

            later = compute_focused_ms(0, intervals, now_ms + 1000)
            self.assertGreaterEqual(later, value, "时间推进结果不减少")

    def test_normalize_drops_invalid_and_zero_length(self):
        dirty = [
            None,
            PauseInterval(float("nan"), 10),
            PauseInterval(30, 30),
            PauseInterval(40, 20),
            PauseInterval(5, 6),
        ]
        merged = normalize_intervals(dirty, 0, 100)
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0].start_ms, merged[0].end_ms), (5, 6))


if __name__ == "__main__":
    unittest.main()
