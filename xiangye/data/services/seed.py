"""预置场景模板（§7.1）：打包习惯 + 专注目标 + 规则 + 储蓄目标。

只在用户主动点击「启用示例模板」时调用，不自动写入用户数据。
"""

from ..db import Database
from ..repositories.habits import create_habit, create_savings_goal, create_template, set_template_habits
from ..repositories.ledger import create_rule

PRESETS = {
    "study": {"name": "学习", "habits": ["阅读 20 分钟", "整理笔记"], "focus": 45, "budget": 40_000},
    "fitness": {"name": "健身", "habits": ["训练 30 分钟", "拉伸"], "focus": 40, "budget": 30_000},
    "exam": {
        "name": "备考冲刺",
        "habits": ["晨间复盘 20 分钟", "背单词 40 个", "数学错题 1 组"],
        "focus": 45,
        "budget": 60_000,
    },
    "quit_sugar": {"name": "戒奶茶", "habits": ["今日无含糖饮料"], "focus": 20, "budget": 20_000},
}


def seed_preset_template(db: Database, now_ms: int, preset: str = "exam") -> str:
    config = PRESETS[preset]
    with db.transaction():
        template = create_template(
            db,
            name=config["name"],
            now_ms=now_ms,
            focus_preset_ms=config["focus"] * 60_000,
            budget_limit_cents=config["budget"],
            is_preset=True,
        )
        habit_ids = [
            create_habit(db, name=name, now_ms=now_ms, template_id=template.id).id
            for name in config["habits"]
        ]
        set_template_habits(db, template.id, habit_ids, now_ms)

        goal = create_savings_goal(db, name="旅行", target_cents=500_000, now_ms=now_ms)

        create_rule(
            db,
            name="专注换时间资产",
            trigger_type="focus.committed",
            trigger_ref_id=None,
            action_type="timeAsset.deposit",
            action_payload={},
            now_ms=now_ms,
        )
        create_rule(
            db,
            name="专注存钱",
            trigger_type="focus.committed",
            trigger_ref_id=None,
            action_type="savings.deposit",
            action_payload={"goalId": goal.id, "centsPerHour": 500},
            now_ms=now_ms,
        )
        create_rule(
            db,
            name="专注记零支出",
            trigger_type="focus.committed",
            trigger_ref_id=None,
            action_type="txn.create",
            action_payload={"amountCents": 0},
            now_ms=now_ms,
        )
        create_rule(
            db,
            name="打卡记零支出",
            trigger_type="checkin.done",
            trigger_ref_id=habit_ids[0] if habit_ids else None,
            action_type="txn.create",
            action_payload={"amountCents": 0},
            now_ms=now_ms,
        )
        return template.id
