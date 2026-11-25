import unittest

from xiangye.core.config.rates import DEFAULT_RATES, with_rates
from xiangye.core.rules.engine import RuleRecord, plan_rule_effects

MIN = 60_000


def rule(**overrides):
    base = dict(
        id="r1",
        name="测试规则",
        trigger_type="focus.committed",
        trigger_ref_id=None,
        action_type="timeAsset.deposit",
        action_payload={},
        enabled=True,
        created_at=0,
        updated_at=0,
    )
    base.update(overrides)
    return RuleRecord(**base)


FOCUS_EVENT = {
    "id": "s1",
    "type": "focus.committed",
    "at_ms": 1000,
    "template_id": "t1",
    "habit_id": "h1",
    "focused_ms": 47 * MIN,
}


class RuleEngineTest(unittest.TestCase):
    def test_time_asset_one_to_one(self):
        plan = plan_rule_effects([rule()], FOCUS_EVENT, DEFAULT_RATES)
        self.assertEqual(len(plan.effects), 1)
        action = plan.effects[0].action
        self.assertEqual(action["kind"], "timeAsset.deposit")
        self.assertEqual(action["delta_ms"], 47 * MIN)

    def test_savings_at_five_yuan_per_hour(self):
        plan = plan_rule_effects(
            [
                rule(
                    id="r2",
                    action_type="savings.deposit",
                    action_payload={"goalId": "g1", "centsPerHour": 500},
                )
            ],
            FOCUS_EVENT,
            DEFAULT_RATES,
        )
        action = plan.effects[0].action
        self.assertEqual(action["kind"], "savings.deposit")
        self.assertEqual(action["amount_cents"], 392)
        self.assertEqual(action["goal_id"], "g1")

    def test_zero_amount_txn_type_is_zero(self):
        plan = plan_rule_effects(
            [rule(id="r3", action_type="txn.create", action_payload={"amountCents": 0})],
            FOCUS_EVENT,
            DEFAULT_RATES,
        )
        action = plan.effects[0].action
        self.assertEqual(action["amount_cents"], 0)
        self.assertEqual(action["txn_type"], "zero")
        self.assertFalse(action["is_impulse"])

    def test_disabled_rule_skipped(self):
        plan = plan_rule_effects([rule(enabled=False)], FOCUS_EVENT, DEFAULT_RATES)
        self.assertEqual(len(plan.effects), 0)

    def test_trigger_ref_mismatch(self):
        plan = plan_rule_effects([rule(trigger_ref_id="other")], FOCUS_EVENT, DEFAULT_RATES)
        self.assertEqual(len(plan.effects), 0)

    def test_run_id_stable(self):
        r = rule()
        a = plan_rule_effects([r], FOCUS_EVENT, DEFAULT_RATES)
        b = plan_rule_effects([r], FOCUS_EVENT, DEFAULT_RATES)
        self.assertEqual(a, b)
        self.assertEqual(a.effects[0].run_id, "r1@s1")

    def test_savings_without_goal_skipped(self):
        plan = plan_rule_effects(
            [rule(action_type="savings.deposit", action_payload={})],
            FOCUS_EVENT,
            DEFAULT_RATES,
        )
        self.assertEqual(len(plan.effects), 0)
        self.assertEqual(len(plan.skipped), 1)
        self.assertIn("savingsGoalId", plan.skipped[0]["reason"])

    def test_txn_cannot_trigger_txn(self):
        plan = plan_rule_effects(
            [rule(trigger_type="txn.created", action_type="txn.create")],
            {"id": "tx1", "type": "txn.created", "at_ms": 1, "category_id": "c1"},
            DEFAULT_RATES,
        )
        self.assertEqual(len(plan.effects), 0)
        self.assertEqual(len(plan.skipped), 1)

    def test_payload_ratio_overrides_config(self):
        plan = plan_rule_effects(
            [rule(action_payload={"ratio": 0.5})],
            FOCUS_EVENT,
            with_rates({"time_asset_yield_per_hour": 2}),
        )
        self.assertEqual(plan.effects[0].action["delta_ms"], int(47 * MIN * 0.5))

    def test_zero_duration_no_deposit(self):
        plan = plan_rule_effects(
            [rule()],
            {"id": "s0", "type": "focus.committed", "at_ms": 1, "focused_ms": 0},
            DEFAULT_RATES,
        )
        self.assertEqual(len(plan.effects), 0)


if __name__ == "__main__":
    unittest.main()
