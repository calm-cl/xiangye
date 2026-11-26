"""同步设置与执行界面。

同步是同步执行 + 协作式取消：进度回调里 processEvents 让界面重绘，
避免把 SQLite 连接跨线程使用。包体通常只有几 MB，可接受。
"""

import time

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QProgressBar,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from PyQt5.QtWidgets import QAbstractItemView, QHeaderView

from ..sync.merge import list_conflicts, resolve_conflict
from ..sync.package import SyncError
from ..sync.service import SyncConfig, SyncService
from .theme import COLORS
from .widgets import Card, GhostButton, H1, H2, Muted, PrimaryButton, Row, Tiny


def _fmt(ms: int) -> str:
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000))
    except (OSError, ValueError):
        return "—"


class SyncDialog(QDialog):
    synced = pyqtSignal()

    def __init__(self, service: SyncService, parent=None):
        super().__init__(parent)
        self.service = service
        self._running = False
        self._cancelled = False
        self._conflicts = []

        self.setWindowTitle("加密文件同步")
        self.resize(680, 820)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)

        layout.addWidget(H1("加密文件同步"))
        layout.addWidget(
            Muted(
                "同步包在本机用同步口令加密后再上传，服务端只见到密文。"
                "两台设备的同步口令必须一致；登录密码可以不同。"
            )
        )

        form = Card()
        form.body.addWidget(Tiny("同步方式"))
        self.kind_combo = QComboBox()
        self.kind_combo.addItem("本地文件夹 / 已挂载网盘", "local")
        self.kind_combo.addItem("WebDAV", "webdav")
        self.kind_combo.addItem("S3 兼容对象存储", "s3")
        self.kind_combo.currentIndexChanged.connect(self._sync_kind_fields)
        form.body.addWidget(self.kind_combo)

        self.local_box = Card(variant="cardSoft")
        self.local_box.body.addWidget(Tiny("文件夹路径"))
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(r"例如 D:\XiangyeSync 或已挂载的网盘目录")
        self.local_box.body.addWidget(self.path_edit)
        form.body.addWidget(self.local_box)

        self.dav_box = Card(variant="cardSoft")
        self.dav_box.body.addWidget(Tiny("WebDAV 文件地址（含文件名）"))
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://dav.example.com/xiangye/xiangye-sync.bin")
        self.dav_box.body.addWidget(self.url_edit)
        self.dav_box.body.addWidget(Tiny("用户名"))
        self.dav_user = QLineEdit()
        self.dav_box.body.addWidget(self.dav_user)
        self.dav_box.body.addWidget(Tiny("密码（加密保存在本机，不写日志）"))
        self.dav_pass = QLineEdit()
        self.dav_pass.setEchoMode(QLineEdit.Password)
        self.dav_box.body.addWidget(self.dav_pass)
        form.body.addWidget(self.dav_box)

        self.s3_box = Card(variant="cardSoft")
        for label, attr, placeholder, secret in [
            ("Endpoint", "s3_endpoint", "https://s3.example.com", False),
            ("Bucket", "s3_bucket", "my-bucket", False),
            ("对象键", "s3_key", "xiangye-sync.bin", False),
            ("Region", "s3_region", "us-east-1", False),
            ("Access Key", "s3_ak", "", False),
            ("Secret Key（加密保存）", "s3_sk", "", True),
        ]:
            self.s3_box.body.addWidget(Tiny(label))
            edit = QLineEdit()
            edit.setPlaceholderText(placeholder)
            if secret:
                edit.setEchoMode(QLineEdit.Password)
            setattr(self, attr, edit)
            self.s3_box.body.addWidget(edit)
        form.body.addWidget(self.s3_box)

        form.body.addWidget(Tiny("同步口令（两台设备必须一致，忘记后无法解密远端包）"))
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.Password)
        self.pass_edit.setPlaceholderText("留空表示使用已保存的同步口令")
        form.body.addWidget(self.pass_edit)
        self.remember_check = QCheckBox("在本机保存同步口令（用登录密钥加密）")
        form.body.addWidget(self.remember_check)

        auto_row = Row()
        auto_row.add(Tiny("自动同步间隔（0 = 关闭）"))
        self.auto_spin = QSpinBox()
        self.auto_spin.setRange(0, 1440)
        self.auto_spin.setSuffix(" 分钟")
        auto_row.add(self.auto_spin)
        auto_row.add(1)
        form.body.addWidget(auto_row)
        layout.addWidget(form)

        self.last_label = Muted("")
        self.result_label = Muted("")
        layout.addWidget(self.last_label)
        layout.addWidget(self.result_label)

        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.phase_label = Tiny("")
        layout.addWidget(self.phase_label)
        self.progress.hide()
        self.phase_label.hide()

        actions = Row(spacing=8)
        self.save_button = GhostButton("保存配置")
        self.save_button.clicked.connect(self._save_only)
        self.sync_button = PrimaryButton("立即同步")
        self.sync_button.clicked.connect(self._start_sync)
        self.cancel_button = GhostButton("取消")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel)
        close_button = GhostButton("关闭")
        close_button.clicked.connect(self.accept)
        actions.add(self.save_button)
        actions.add(self.sync_button)
        actions.add(self.cancel_button)
        actions.add(1)
        actions.add(close_button)
        layout.addWidget(actions)

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
        self.error.hide()
        layout.addWidget(self.error)

        layout.addWidget(H2("待处理冲突"))
        layout.addWidget(
            Muted("同一记录两台设备都改过时不会自动取一边。选择一行后决定保留哪边。")
        )
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["表", "记录", "本地更新", "远端更新"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(140)
        layout.addWidget(self.table)

        conflict_actions = Row(spacing=8)
        self.keep_remote = GhostButton("采用远端")
        self.keep_remote.clicked.connect(lambda: self._resolve("remote"))
        self.keep_local = GhostButton("保留本地")
        self.keep_local.clicked.connect(lambda: self._resolve("local"))
        conflict_actions.add(self.keep_remote)
        conflict_actions.add(self.keep_local)
        conflict_actions.add(1)
        layout.addWidget(conflict_actions)

        self._load_config()
        self.refresh_conflicts()

    # ---------- 配置 ----------
    def _sync_kind_fields(self) -> None:
        kind = self.kind_combo.currentData()
        self.local_box.setVisible(kind == "local")
        self.dav_box.setVisible(kind == "webdav")
        self.s3_box.setVisible(kind == "s3")

    def _load_config(self) -> None:
        try:
            config = self.service.load_config()
        except SyncError as exc:
            self._show_error(exc.message)
            config = None
        if config is None:
            self._sync_kind_fields()
            self.remember_check.setChecked(self.service.has_saved_passphrase())
            self.last_label.setText(f"上次同步：{self.service.last_result()}")
            return
        index = self.kind_combo.findData(config.kind)
        self.kind_combo.setCurrentIndex(max(0, index))
        self.path_edit.setText(config.path)
        self.url_edit.setText(config.url)
        self.dav_user.setText(config.username)
        self.dav_pass.setText(config.password)
        self.s3_endpoint.setText(config.endpoint)
        self.s3_bucket.setText(config.bucket)
        self.s3_key.setText(config.object_key)
        self.s3_region.setText(config.region)
        self.s3_ak.setText(config.access_key)
        self.s3_sk.setText(config.secret_key)
        self.auto_spin.setValue(int(config.auto_minutes))
        self.remember_check.setChecked(self.service.has_saved_passphrase())
        self._sync_kind_fields()
        self.last_label.setText(f"上次同步：{self.service.last_result()}")

    def _config_from_form(self) -> SyncConfig:
        return SyncConfig(
            kind=self.kind_combo.currentData(),
            path=self.path_edit.text().strip(),
            url=self.url_edit.text().strip(),
            username=self.dav_user.text().strip(),
            password=self.dav_pass.text(),
            endpoint=self.s3_endpoint.text().strip(),
            bucket=self.s3_bucket.text().strip(),
            object_key=self.s3_key.text().strip() or "xiangye-sync.bin",
            region=self.s3_region.text().strip() or "us-east-1",
            access_key=self.s3_ak.text().strip(),
            secret_key=self.s3_sk.text(),
            auto_minutes=int(self.auto_spin.value()),
        )

    def _validate(self, config: SyncConfig) -> None:
        if config.kind == "local" and not config.path:
            raise SyncError("not_configured", "请填写本地同步文件夹路径。")
        if config.kind == "webdav" and not config.url:
            raise SyncError("not_configured", "请填写 WebDAV 文件地址。")
        if config.kind == "s3" and not (config.endpoint and config.bucket and config.object_key):
            raise SyncError("not_configured", "请填写 S3 的 endpoint、bucket 与对象键。")

    def _save_config(self) -> bool:
        config = self._config_from_form()
        try:
            self._validate(config)
            phrase = self.pass_edit.text()
            self.service.save_config(
                config, phrase or None, self.remember_check.isChecked()
            )
        except SyncError as exc:
            self._show_error(exc.message)
            return False
        self._clear_error()
        return True

    def _save_only(self) -> None:
        if self._save_config():
            self.result_label.setText("配置已保存。")
            self.last_label.setText(f"上次同步：{self.service.last_result()}")

    # ---------- 同步 ----------
    def _start_sync(self) -> None:
        if self._running:
            return
        if not self._save_config():
            return
        phrase = self.pass_edit.text() or self.service.saved_passphrase()
        if not phrase:
            self._show_error("请输入同步口令；不保存时每次同步都需要重新输入。")
            return
        self._running = True
        self._cancelled = False
        self._set_busy(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.phase_label.setText("准备中…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.service.sync(
                phrase, progress=self._on_progress, cancelled=lambda: self._cancelled
            )
        except SyncError as exc:
            self.service.record_failure(exc)
            self.phase_label.setText("已停止")
            self._show_error(exc.message)
        except Exception as exc:  # noqa: BLE001 - 未预期错误也要可见
            error = SyncError("unexpected", f"同步失败：{exc}")
            self.service.record_failure(error)
            self.phase_label.setText("已停止")
            self._show_error(error.message)
        else:
            self._clear_error()
            self.result_label.setText("")
            self.phase_label.setText("完成")
            self.progress.setRange(0, 100)
            self.progress.setValue(100)
            self.refresh_conflicts()
            self.synced.emit()
        finally:
            QApplication.restoreOverrideCursor()
            self._set_busy(False)
            self._running = False
            self.last_label.setText(f"上次同步：{self.service.last_result()}")

    def _on_progress(self, phase: str, done: int, total: int) -> None:
        if self._cancelled:
            return
        if phase == "download":
            self.phase_label.setText("下载并校验…")
        else:
            self.phase_label.setText("加密上传…")
        if total > 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(min(99, done * 100 // total))
        else:
            self.progress.setRange(0, 0)
        QApplication.processEvents()

    def _cancel(self) -> None:
        self._cancelled = True
        self.phase_label.setText("正在取消…")

    def _set_busy(self, busy: bool) -> None:
        if busy:
            self.progress.show()
            self.phase_label.show()
        for widget in (
            self.kind_combo,
            self.path_edit,
            self.url_edit,
            self.dav_user,
            self.dav_pass,
            self.s3_endpoint,
            self.s3_bucket,
            self.s3_key,
            self.s3_region,
            self.s3_ak,
            self.s3_sk,
            self.pass_edit,
            self.remember_check,
            self.auto_spin,
        ):
            widget.setEnabled(not busy)
        self.save_button.setEnabled(not busy)
        self.sync_button.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)

    # ---------- 冲突 ----------
    def refresh_conflicts(self) -> None:
        self._conflicts = list_conflicts(self.service.db)
        self.table.setRowCount(len(self._conflicts))
        for row, item in enumerate(self._conflicts):
            values = [
                item["table_name"],
                item["record_id"],
                _fmt(item["local_updated"]),
                _fmt(item["remote_updated"]),
            ]
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.keep_remote.setEnabled(bool(self._conflicts))
        self.keep_local.setEnabled(bool(self._conflicts))

    def _resolve(self, strategy: str) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._conflicts):
            self._show_error("请先选择一条冲突。")
            return
        item = self._conflicts[row]
        try:
            resolve_conflict(
                self.service.db, item["table_name"], item["record_id"], strategy
            )
        except SyncError as exc:
            self._show_error(exc.message)
            return
        self.result_label.setText(
            "已采用远端修改。" if strategy == "remote" else "已保留本地修改。"
        )
        self.refresh_conflicts()
        self.synced.emit()

    # ---------- 错误 ----------
    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _clear_error(self) -> None:
        self.error.setText("")
        self.error.hide()
