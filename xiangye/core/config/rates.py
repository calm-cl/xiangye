"""兑换比率配置（对应待定项 Q3，尚未定稿）。

约束：比率不得写死在业务逻辑里。规则引擎与周报都只接受注入的 RatesConfig，
默认值集中在 DEFAULT_RATES，设置页只替换注入值。
"""

from dataclasses import dataclass, replace as dataclass_replace
from typing import Optional


@dataclass(frozen=True)
class RatesConfig:
    # 专注 1 小时折合时间资产比例（1 = 1:1，即 47 分钟专注得 47 分钟资产）。
    time_asset_yield_per_hour: float = 1.0
    # 专注 1 小时自动存入目标储蓄的金额（分）。
    savings_cents_per_hour: int = 500
    # 专注 1 小时可兑换的娱乐/休息额度（分钟）。
    entertainment_minutes_per_focused_hour: int = 30
    # 专注 1 小时可兑换的消费预算（分）。
    budget_cents_per_focused_hour: int = 500


DEFAULT_RATES = RatesConfig()


def with_rates(overrides: Optional[dict] = None) -> RatesConfig:
    """在一组比率上做局部覆盖（设置页保存时使用）。未知键忽略。"""
    if not overrides:
        return DEFAULT_RATES
    valid = {}
    for key, value in overrides.items():
        if hasattr(DEFAULT_RATES, key) and value is not None:
            valid[key] = value
    return dataclass_replace(DEFAULT_RATES, **valid)


def rates_to_dict(rates: RatesConfig) -> dict:
    return {
        "time_asset_yield_per_hour": rates.time_asset_yield_per_hour,
        "savings_cents_per_hour": rates.savings_cents_per_hour,
        "entertainment_minutes_per_focused_hour": rates.entertainment_minutes_per_focused_hour,
        "budget_cents_per_focused_hour": rates.budget_cents_per_focused_hour,
    }
