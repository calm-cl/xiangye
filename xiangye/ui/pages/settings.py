"""设置页：比率可配置（Q3 未定，先不写死）、导出无门槛、示例模板按需启用。"""

from pathlib import Path

from PyQt5.QtCore import QDateTime
from PyQt5.QtWidgets import QDoubleSpinBox, QFileDialog, QFormLayout, QLabel, QSpinBox

from ...core.config.rates import RatesConfig
from ...data.export.bundle import build_export_bundle
from ...data.services.boot import AppSettings, save_settings
from ...data.services.seed import PRESETS, seed_preset_template
from ..theme import COLORS
from ..widgets import Card, GhostButton, H2, Muted, Page, PrimaryButton, Row, Tiny


class SettingsPage(Page):
    def __init__(self, window, parent=None):
        super().__init__("设置", "比率与预算都在这里改，业务代码不写死数字。", parent)
        self.win = window

        rates_card = Card()
        rates_card.body.addWidget(H2("兑换比率"))
        rates_card.body.addWidget(
            Muted("Q3 尚未定稿：这里只是可改的注入值，改完立刻对规则与周报生效。")
        )
        form = QFormLayout()
        self.yield_rate = QDoubleSpinBox()
        self.yield_rate.setRange(0, 5)
        self.yield_rate.setDecimals(1)
        self.yield_rate.setSingleStep(0.5)
        self.yield_rate.setSuffix(" 倍")
        form.addRow(Tiny("专注 1 小时 → 时间资产"), self.yield_rate)

        self.savings_rate = QSpinBox()
        self.savings_rate.setRange(0, 100_000)
        self.savings_rate.setSuffix(" 分 / 小时")
        form.addRow(Tiny("专注 1 小时 → 目标储蓄"), self.savings_rate)

        self.entertainment_rate = QSpinBox()
        self.entertainment_rate.setRange(0, 600)
        self.entertainment_rate.setSuffix(" 分钟 / 小时")
        form.addRow(Tiny("专注 1 小时 → 娱乐额度"), self.entertainment_rate)

        self.budget_rate = QSpinBox()
        self.budget_rate.setRange(0, 100_000)
        self.budget_rate.setSuffix(" 分 / 小时")
        form.addRow(Tiny("专注 1 小时 → 消费预算"), self.budget_rate)

        self.week_budget = QSpinBox()
        self.week_budget.setRange(0, 1_000_000)
        self.week_budget.setSuffix(" 元 / 周")
        form.addRow(Tiny("本周支出预算（0 = 不设）"), self.week_budget)

        self.focus_goal = QSpinBox()
        self.focus_goal.setRange(0, 6000)
        self.focus_goal.setSuffix(" 分钟 / 周")
        form.addRow(Tiny("每周专注目标（0 = 不设）"), self.focus_goal)

        rates_card.body.addLayout(form)
        save_row = Row()
        save_row.add(1)
        save = PrimaryButton("保存设置")
        save.clicked.connect(self._save)
        save_row.add(save)
        rates_card.body.addWidget(save_row)
        self.add(rates_card)

        export_card = Card()
        export_card.body.addWidget(H2("导出"))
        export_card.body.addWidget(
            Muted("CSV + JSON 全量导出，离线生成。没有会员判断、没有次数限制。")
        )
        export_row = Row()
        self.export_hint = Tiny("")
        export_row.add(self.export_hint, 1)
        export = PrimaryButton("导出到文件…")
        export.clicked.connect(self._export)
        export_row.add(export)
        export_card.body.addWidget(export_row)
        self.add(export_card)

        seed_card = Card()
        seed_card.body.addWidget(H2("示例模板"))
        seed_card.body.addWidget(
            Muted("只在你点击时写入；会创建模板、习惯、储蓄目标与 4 条规则。")
        )
        seed_row = Row(spacing=8)
        for key, config in PRESETS.items():
            button = GhostButton(config["name"])
            button.clicked.connect(lambda _checked, k=key: self._seed(k))
            seed_row.add(button)
        seed_row.add(1)
        seed_card.body.addWidget(seed_row)
        self.add(seed_card)

        info_card = Card(variant="soft")
        info_card.body.addWidget(H2("本地与加密"))
        self.info_label = Muted("")
        info_card.body.addWidget(self.info_label)
        info_card.body.addWidget(
            Muted("财务字段使用 AES-256-GCM 加密后落盘，主密钥由 Windows DPAPI 包裹。密钥不可解时会明确报错，不会重建空库。")
        )
        self.add(info_card)
        self.add_stretch()

    def reload(self) -> None:
        settings = self.win.settings
        rates = settings.rates
        self.yield_rate.setValue(rates.time_asset_yield_per_hour)
        self.savings_rate.setValue(int(rates.savings_cents_per_hour))
        self.entertainment_rate.setValue(int(rates.entertainment_minutes_per_focused_hour))
        self.budget_rate.setValue(int(rates.budget_cents_per_focused_hour))
        self.week_budget.setValue((settings.week_budget_cents or 0) // 100)
        self.focus_goal.setValue((settings.focus_goal_ms or 0) // 60_000)
        self.info_label.setText(
            f"数据目录：{self.win.data_dir}\n"
            f"数据库：{Path(self.win.data_dir) / 'xiangye.db'}\n"
            f"版本：{self.win.app_version}"
        )

    def _save(self) -> None:
        settings = AppSettings(
            tz_offset_minutes=self.win.settings.tz_offset_minutes,
            rates=RatesConfig(
                time_asset_yield_per_hour=self.yield_rate.value(),
                savings_cents_per_hour=self.savings_rate.value(),
                entertainment_minutes_per_focused_hour=self.entertainment_rate.value(),
                budget_cents_per_focused_hour=self.budget_rate.value(),
            ),
            week_budget_cents=self.week_budget.value() * 100 if self.week_budget.value() else None,
            focus_goal_ms=self.focus_goal.value() * 60_000 if self.focus_goal.value() else None,
        )
        save_settings(self.win.db, settings)
        self.win.reload_settings()
        self.win.status("设置已保存，比率立即生效。")
        self.win.refresh_all()

    def _export(self) -> None:
        now = QDateTime.currentMSecsSinceEpoch()
        bundle = build_export_bundle(self.win.db, now, self.win.app_version)
        target, _filter = QFileDialog.getSaveFileName(
            self,
            "导出数据",
            str(Path.home() / "Desktop" / bundle["file_name"]),
            "ZIP (*.zip)",
        )
        if not target:
            return
        try:
            Path(target).write_bytes(bundle["zip_bytes"])
        except OSError as exc:
            self.win.status(f"导出失败：{exc}")
            return
        self.win.status(f"已导出 {len(bundle['files'])} 个文件到 {target}")
        self.export_hint.setText(f"上次导出：{target}")

    def _seed(self, preset: str) -> None:
        seed_preset_template(self.win.db, self.win.now_ms(), preset)
        self.win.status(f"已启用示例模板：{PRESETS[preset]['name']}")
        self.win.refresh_all()
