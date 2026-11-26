"""登录 / 锁屏 / 改密界面。

AuthPanel 同时用于启动登录框与主窗口锁屏层；只依赖 AuthService，不直接碰数据表。
"""

import time

from PyQt5.QtCore import QTimer, pyqtSignal
from PyQt5.QtWidgets import QDialog, QLabel, QLineEdit, QVBoxLayout, QWidget

from ..auth.errors import AuthError
from ..auth.service import AuthService
from ..auth.session import AuthSession
from .theme import COLORS
from .widgets import Card, GhostButton, H1, H2, Muted, PrimaryButton, Row, Tiny

_MODE_TEXT = {
    "setup": ("设置本地密码", "数据用这把钥匙加密。密码丢了，数据就找不回来了。", "设置密码并进入"),
    "login": ("解锁向野", "输入账号与密码继续。", "解锁"),
    "locked": ("已锁定", "手动锁定。输入密码继续。", "解锁"),
    "expired": ("会话已过期", "闲置 15 分钟自动锁定。输入密码继续。", "解锁"),
    "signed_out": ("已退出登录", "数据仍在本地，登录后继续。", "登录"),
}

_SETUP_HINT = (
    "至少 8 位。程序不会上传任何内容；忘记密码无法恢复，请同时保留导出的数据备份。"
    "已有旧版数据会自动迁移，不重建库。"
)
_LOGIN_HINT = "忘记密码 = 数据无法恢复。程序不会重建空库，也不会删除原文件。"


class AuthPanel(QWidget):
    authenticated = pyqtSignal(object, str)  # 主密钥, 用户名

    def __init__(
        self,
        service: AuthService,
        session: AuthSession = None,
        mode: str = "login",
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("root")
        self.service = service
        self.session = session
        self.mode = mode
        self.last_key = None
        self.last_username = ""
        self._unlock_at_ms = 0

        self._countdown = QTimer(self)
        self._countdown.setInterval(500)
        self._countdown.timeout.connect(self._tick_countdown)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 30, 40, 30)
        outer.addStretch(1)

        row = Row()
        row.add(1)
        card = Card()
        card.setFixedWidth(430)
        row.add(card)
        row.add(1)
        outer.addWidget(row)
        outer.addStretch(1)

        card.body.addWidget(H1("向野"))
        self.title = QLabel("")
        self.title.setObjectName("h2")
        card.body.addWidget(self.title)
        self.subtitle = Muted("")
        card.body.addWidget(self.subtitle)
        card.body.addSpacing(8)

        card.body.addWidget(Tiny("账号"))
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("本地账号名")
        card.body.addWidget(self.username_edit)

        card.body.addWidget(Tiny("密码"))
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.returnPressed.connect(self.submit)
        card.body.addWidget(self.password_edit)

        self.confirm_label = Tiny("确认密码")
        self.confirm_edit = QLineEdit()
        self.confirm_edit.setEchoMode(QLineEdit.Password)
        self.confirm_edit.returnPressed.connect(self.submit)
        card.body.addWidget(self.confirm_label)
        card.body.addWidget(self.confirm_edit)

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
        self.error.hide()
        card.body.addWidget(self.error)

        self.submit_button = PrimaryButton("")
        self.submit_button.setMinimumHeight(40)
        self.submit_button.clicked.connect(self.submit)
        card.body.addWidget(self.submit_button)

        self.hint = Muted("")
        card.body.addWidget(self.hint)
        card.body.addWidget(Tiny("本地账号 · 数据不出本机 · 无云同步"))

        self.set_mode(mode)

    # ---------- 模式 ----------
    def set_mode(self, mode: str, message: str = "") -> None:
        self.mode = mode
        self._stop_countdown()
        self._clear_error()
        self.password_edit.clear()
        self.confirm_edit.clear()
        is_setup = mode == "setup"
        self.confirm_label.setVisible(is_setup)
        self.confirm_edit.setVisible(is_setup)

        title, subtitle, action = _MODE_TEXT.get(mode, _MODE_TEXT["login"])
        self.title.setText(title)
        self.subtitle.setText(message or subtitle)
        self.submit_button.setText(action)
        self.hint.setText(_SETUP_HINT if is_setup else _LOGIN_HINT)
        if is_setup:
            if not self.username_edit.text().strip():
                self.username_edit.setText(self.service.default_username())
        else:
            self.username_edit.setText(self.service.default_username())
        self.password_edit.setFocus()

    # ---------- 提交 ----------
    def submit(self) -> None:
        if self._unlock_at_ms and int(time.time() * 1000) < self._unlock_at_ms:
            return
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        try:
            if self.mode == "setup":
                key = self.service.setup(username, password, self.confirm_edit.text())
            else:
                key = self.service.login(username, password)
        except AuthError as exc:
            self._show_error(exc.message)
            if exc.retry_after_ms:
                self._start_countdown(exc.retry_after_ms)
            return

        self.last_key = key
        self.last_username = username
        self._clear_error()
        self.password_edit.clear()
        self.confirm_edit.clear()
        self.authenticated.emit(key, username)

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _clear_error(self) -> None:
        self.error.setText("")
        self.error.hide()

    # ---------- 锁定倒计时 ----------
    def _start_countdown(self, retry_after_ms: int) -> None:
        self._unlock_at_ms = int(time.time() * 1000) + int(retry_after_ms)
        self.submit_button.setEnabled(False)
        self._countdown.start()
        self._tick_countdown()

    def _tick_countdown(self) -> None:
        remaining = self._unlock_at_ms - int(time.time() * 1000)
        if remaining <= 0:
            self._stop_countdown()
            self._clear_error()
            return
        seconds = max(1, (remaining + 999) // 1000)
        self._show_error(f"已锁定，请在 {seconds} 秒后再试。")

    def _stop_countdown(self) -> None:
        self._countdown.stop()
        self._unlock_at_ms = 0
        self.submit_button.setEnabled(True)


class AuthDialog(QDialog):
    """启动时的登录框；关闭即退出，不进入主界面。"""

    def __init__(self, service: AuthService, session: AuthSession = None, parent=None):
        super().__init__(parent)
        self.key = None
        self.username = ""
        self.setWindowTitle("向野 · 登录")
        self.resize(560, 660)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        mode = "setup" if service.state() == "setup" else "login"
        self.panel = AuthPanel(service, session, mode=mode)
        self.panel.authenticated.connect(self._on_success)
        layout.addWidget(self.panel)

    def _on_success(self, key, username) -> None:
        self.key = key
        self.username = username
        self.accept()


class ChangePasswordDialog(QDialog):
    def __init__(self, service: AuthService, username: str, parent=None):
        super().__init__(parent)
        self.service = service
        self.username = username
        self.setWindowTitle("修改密码")
        self.setFixedWidth(430)
        self.changed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(10)
        layout.addWidget(H2("修改密码"))
        layout.addWidget(Muted("主密钥不变，已有数据仍然可读；旧密码会立刻失效。"))

        layout.addWidget(Tiny("当前密码"))
        self.current_edit = QLineEdit()
        self.current_edit.setEchoMode(QLineEdit.Password)
        layout.addWidget(self.current_edit)

        layout.addWidget(Tiny("新密码"))
        self.new_edit = QLineEdit()
        self.new_edit.setEchoMode(QLineEdit.Password)
        layout.addWidget(self.new_edit)

        layout.addWidget(Tiny("确认新密码"))
        self.confirm_edit = QLineEdit()
        self.confirm_edit.setEchoMode(QLineEdit.Password)
        self.confirm_edit.returnPressed.connect(self._save)
        layout.addWidget(self.confirm_edit)

        self.error = QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {COLORS['danger']}; font-size: 12px;")
        self.error.hide()
        layout.addWidget(self.error)

        buttons = Row()
        buttons.add(1)
        cancel = GhostButton("取消")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("保存新密码")
        save.clicked.connect(self._save)
        buttons.add(cancel)
        buttons.add(save)
        layout.addWidget(buttons)

    def _save(self) -> None:
        try:
            self.service.change_password(
                self.username,
                self.current_edit.text(),
                self.new_edit.text(),
                self.confirm_edit.text(),
            )
        except AuthError as exc:
            self.error.setText(exc.message)
            self.error.show()
            return
        self.changed = True
        self.accept()
