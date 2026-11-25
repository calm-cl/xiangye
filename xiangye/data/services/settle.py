"""结算事务（§5.9）。

会话提交 + 规则执行（时间资产 / 储蓄 / 零支出记账）全部在一个本地事务里。
UI 等待的是「本地写完」，不是网络。
"""

from dataclasses import dataclass, field
from typing import List, Optional

from ...core.config.rates import RatesConfig
from ...core.dates import local_date_of
from ...core.rules.engine import RuleRecord, plan_rule_effects
from ...core.timer.focus_machine import apply_focus_event
from ...core.timer.settle import plan_settlement
from ..db import Database
from ..repositories.ledger import (
    attach_rule_run_result,
    claim_rule_run,
    list_rule_runs,
    soft_delete_txn,
)
from ..repositories.sessions import get_session, save_session
from .effects import apply_planned_action


@dataclass
class SettleResult:
    session_id: str
    focused_ms: int
    clock_anomaly: bool
    already_committed: bool
    effects: List[dict] = field(default_factory=list)
    skipped: List[dict] = field(default_factory=list)


def settle_focus_session(
    db: Database,
    session_id: str,
    end_ms: int,
    now_ms: int,
    tz_offset_minutes: int,
    rules: List[RuleRecord],
    rates: RatesConfig,
    tag_ids: Optional[List[str]] = None,
    remark: Optional[str] = None,
) -> SettleResult:
    with db.transaction():
        session = get_session(db, session_id)
        if session is None:
            raise ValueError(f"会话不存在：{session_id}")

        if session.state == "committed":
            return SettleResult(
                session_id=session.id,
                focused_ms=session.focused_ms or 0,
                clock_anomaly=session.clock_anomaly,
                already_committed=True,
            )

        if session.state not in ("settling", "pendingReview"):
            raise ValueError(f"当前状态 {session.state} 不能结算")

        plan = plan_settlement(session, end_ms)
        committed = apply_focus_event(
            session,
            {
                "type": "COMMIT",
                "end_ms": plan.end_ms,
                "focused_ms": plan.focused_ms,
                "clock_anomaly": plan.clock_anomaly,
            },
        )
        if tag_ids is not None:
            committed.tag_ids = list(tag_ids)
        if remark is not None:
            committed.remark = remark
        save_session(db, committed)

        rule_plan = plan_rule_effects(
            rules,
            {
                "id": session.id,
                "type": "focus.committed",
                "at_ms": plan.end_ms,
                "template_id": session.template_id,
                "habit_id": session.habit_id,
                "focused_ms": plan.focused_ms,
            },
            rates,
            now_ms,
        )

        local_date = local_date_of(plan.end_ms, tz_offset_minutes)
        effects: List[dict] = []

        for effect in rule_plan.effects:
            claimed = claim_rule_run(
                db,
                run_id=effect.run_id,
                rule_id=effect.rule_id,
                trigger_event_id=session.id,
                result_type=effect.action["kind"],
                now_ms=now_ms,
            )
            if not claimed:
                continue

            result_id = apply_planned_action(
                db,
                effect.action,
                {
                    "now_ms": now_ms,
                    "local_date": local_date,
                    "run_id": effect.run_id,
                    "template_id": session.template_id,
                },
            )
            attach_rule_run_result(db, effect.run_id, result_id)
            effects.append(
                {
                    "rule_id": effect.rule_id,
                    "run_id": effect.run_id,
                    "result_type": effect.action["kind"],
                    "result_id": result_id,
                }
            )

        return SettleResult(
            session_id=session.id,
            focused_ms=plan.focused_ms,
            clock_anomaly=plan.clock_anomaly,
            already_committed=False,
            effects=effects,
            skipped=rule_plan.skipped,
        )


def undo_settlement(db: Database, session_id: str, now_ms: int) -> int:
    """撤销派生账务：只回退规则产生的流水，会话保持 committed（专注时长真实发生）。

    通过「反向流水」而不是删行，保证可审计、可导出。
    """
    from ..repositories.ledger import insert_time_asset_entry

    with db.transaction():
        runs = db.all(
            "SELECT id, result_type, result_id FROM rule_run "
            "WHERE trigger_event_id = ? AND status = 'applied'",
            [session_id],
        )
        reversed_count = 0
        for run in runs:
            if run["result_type"] == "timeAsset.deposit":
                entry = db.get(
                    "SELECT delta_ms FROM time_asset_entry WHERE ref_id = ? "
                    "ORDER BY created_at DESC LIMIT 1",
                    [run["id"]],
                )
                if entry and db.cipher:
                    delta = db.cipher.decrypt_int("time_asset_entry", "delta_ms", entry["delta_ms"])
                    insert_time_asset_entry(
                        db, delta_ms=-delta, reason="reversal", now_ms=now_ms, ref_id=run["id"]
                    )
            elif run["result_id"]:
                soft_delete_txn(db, run["result_id"], now_ms)
            db.run("UPDATE rule_run SET status = 'undone' WHERE id = ?", [run["id"]])
            reversed_count += 1
        return reversed_count


def settlement_runs(db: Database, session_id: str) -> List[dict]:
    return list_rule_runs(db, session_id)
