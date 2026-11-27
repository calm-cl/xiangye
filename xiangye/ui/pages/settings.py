"""设置页：比率可配置（Q3 未定，先不写死）、导出无门槛、示例模板按需启用。"""

from pathlib import Path

from PyQt5.QtCore import QDateTime
from PyQt5.QtWidgets import QDoubleSpinBox, QFileDialog, QFormLayout, QLabel, QSpinBox

from ...core.config.rates import RatesConfig
from ...data.export.bundle import build_export_bundle
from ...data.services.boot import AppSettings, save_settings
from ...data.services.seed import PRESETS, seed_preset_template
from ...sync.merge import conflict_count
from ...sync.package import SyncError
from ..auth import ChangePasswordDialog
from ..manage import ManageDialog
from ..shortcuts import tooltip
from ..sync import SyncDialog
from ..theme import COLORS
from ..widgets import Card, DangerButton, GhostButton, H2, Muted, Page, PrimaryButton, Row, Tiny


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
        export.setToolTip(tooltip("导出数据", "Ctrl+E"))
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

        manage_card = Card()
        manage_card.body.addWidget(H2("清单管理"))
        manage_card.body.addWidget(
            Muted("习惯、场景模板、储蓄目标与灵感的归档/恢复都在这里；删除一律是软删，历史保留。")
        )
        manage_row = Row()
        manage = GhostButton("打开清单管理…")
        manage.clicked.connect(self._open_manage)
        manage_row.add(manage)
        manage_row.add(1)
        manage_card.body.addWidget(manage_row)
        self.add(manage_card)

        info_card = Card(variant="soft")
        info_card.body.addWidget(H2("本地与加密"))
        self.info_label = Muted("")
        info_card.body.addWidget(self.info_label)
        info_card.body.addWidget(
            Muted("财务字段使用 AES-256-GCM 加密后落盘；主密钥由登录密码派生的密钥包裹。密钥不可解时会明确报错，不会重建空库。")
        )
        self.add(info_card)

        security_card = Card()
        security_card.body.addWidget(H2("账号与安全"))
        self.account_label = Muted("")
        security_card.body.addWidget(self.account_label)
        security_row = Row(spacing=8)
        self.change_button = GhostButton("修改密码…")
        self.change_button.clicked.connect(self._change_password)
        self.lock_button = GhostButton("立即锁定")
        self.lock_button.setToolTip(tooltip("立即锁定", "Ctrl+L"))
        self.lock_button.clicked.connect(lambda: self.win.lock("manual"))
        self.signout_button = GhostButton("退出登录")
        self.signout_button.clicked.connect(self.win.sign_out)
        security_row.add(self.change_button)
        security_row.add(self.lock_button)
        security_row.add(self.signout_button)
        security_row.add(1)
        security_card.body.addWidget(security_row)
        security_card.body.addWidget(Muted("闲置 15 分钟自动锁定，也可按 Ctrl+L 立即锁定。忘记密码 = 数据无法恢复。"))

        self.legacy_row = Row(spacing=8)
        self.legacy_label = Muted("")
        self.legacy_delete = DangerButton("删除旧密钥备份")
        self.legacy_delete.clicked.connect(self._remove_legacy_backup)
        self.legacy_row.add(self.legacy_label, 1)
        self.legacy_row.add(self.legacy_delete)
        security_card.body.addWidget(self.legacy_row)
        self.add(security_card)

        sync_card = Card()
        sync_card.body.addWidget(H2("加密文件同步"))
        sync_card.body.addWidget(
            Muted(
                "同步包在本机用同步口令加密后再上传到你自己的网盘或对象存储，"
                "服务端只能看到密文。两台设备的同步口令要一致，登录密码可以不同。"
            )
        )
        self.sync_status = Muted("")
        sync_card.body.addWidget(self.sync_status)
        sync_row = Row(spacing=8)
        self.sync_now = PrimaryButton("立即同步")
        self.sync_now.clicked.connect(self._sync_now)
        self.sync_settings = GhostButton("同步设置…")
        self.sync_settings.clicked.connect(self._open_sync)
        sync_row.add(self.sync_now)
        sync_row.add(self.sync_settings)
        sync_row.add(1)
        sync_card.body.addWidget(sync_row)
        sync_card.body.addWidget(
            Muted("按记录 updatedAt 合并，不整包覆盖；两边都改过时留在「待处理冲突」由你决定，不会静默取一边。")
        )
        self.add(sync_card)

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
        enabled = self.win.auth_service is not None
        username = self.win.session.username if self.win.session else ""
        self.account_label.setText(
            f"当前账号：{username or '未登录'} · 本地密码登录（PBKDF2-SHA256）"
            if enabled
            else "未启用登录（仅测试环境会这样运行）。"
        )
        for button in (self.change_button, self.lock_button, self.signout_button):
            button.setEnabled(enabled)
        legacy = self.win.auth_service.legacy_backup_path() if enabled else None
        self.legacy_label.setText(
            f"旧版 DPAPI 密钥备份仍在：{legacy.name}。删除后只认登录密码。" if legacy else ""
        )
        self.legacy_row.setVisible(legacy is not None)
        self._reload_sync()

    def _reload_sync(self) -> None:
        service = getattr(self.win, "sync_service", None)
        if service is None:
            self.sync_status.setText("未启用同步：需要先解锁本地库。")
            self.sync_now.setEnabled(False)
            self.sync_settings.setEnabled(False)
            return
        try:
            config = service.load_config()
        except SyncError as exc:
            self.sync_status.setText(f"同步配置不可读：{exc.message}")
            self.sync_now.setEnabled(False)
            self.sync_settings.setEnabled(True)
            return
        conflicts = conflict_count(self.win.db)
        if config is None:
            text = f"尚未配置同步目标。上次同步：{service.last_result()}"
        else:
            text = (
                f"目标：{config.describe()}\n"
                f"上次同步：{service.last_result()} · 待处理冲突 {conflicts} 条"
            )
        self.sync_status.setText(text)
        self.sync_now.setEnabled(True)
        self.sync_settings.setEnabled(True)

    def _open_sync(self) -> None:
        service = getattr(self.win, "sync_service", None)
        if service is None:
            return
        dialog = SyncDialog(service, self)
        dialog.synced.connect(self._after_sync)
        dialog.exec_()
        self.reload()

    def _after_sync(self) -> None:
        self.win.refresh_all()
        self.reload()

    def _open_manage(self) -> None:
        dialog = ManageDialog(self.win.db, self.win.now_ms, self)
        dialog.exec_()
        self.win.refresh_all()

    def _sync_now(self) -> None:
        if self.win.run_sync():
            self.reload()

    def _change_password(self) -> None:
        if self.win.auth_service is None:
            return
        dialog = ChangePasswordDialog(self.win.auth_service, self.win.session.username, self)
        if dialog.exec_() and dialog.changed:
            self.win.status("密码已修改；旧数据仍然可读。")

    def _remove_legacy_backup(self) -> None:
        if self.win.auth_service is None:
            return
        try:
            removed = self.win.auth_service.remove_legacy_backup()
        except Exception as exc:  # noqa: BLE001 - 删除失败要提示原因
            self.win.status(f"删除旧密钥备份失败：{exc}")
            return
        self.win.status("已删除旧密钥备份，现在只能用登录密码解锁。" if removed else "没有可删除的旧密钥备份。")
        self.reload()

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
