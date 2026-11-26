"""跨页面守卫与锁屏渲染（离屏 Qt）。"""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication  # noqa: E402

from xiangye.auth.service import AuthService  # noqa: E402
from xiangye.auth.session import AuthSession, AuthState  # noqa: E402
from xiangye.data.crypto import FieldCipher  # noqa: E402
from xiangye.data.db import Database  # noqa: E402
from xiangye.data.services.boot import load_settings  # noqa: E402
from xiangye.ui.main_window import MainWindow  # noqa: E402

PASSWORD = "guard-test-password"


class GuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.db = Database(str(self.data_dir / "xiangye.db"))
        self.db.migrate()
        self.service = AuthService(self.data_dir, self.db, iterations=50_000)
        self.service.setup("我", PASSWORD, PASSWORD)
        key = self.service.login("我", PASSWORD)
        self.db.cipher = FieldCipher(key)
        self.session = AuthSession()
        self.session.activate(key, "我", 1)
        self.window = MainWindow(
            self.db,
            load_settings(self.db),
            self.data_dir,
            "test",
            auth_service=self.service,
            auth_session=self.session,
        )

    def tearDown(self):
        QApplication.instance().removeEventFilter(self.window)
        self.window.deleteLater()
        try:
            self.db.close()
        except Exception:  # noqa: BLE001 - 已关闭
            pass
        self.tmp.cleanup()

    def test_lock_blocks_navigation_and_unlock_restores_cipher(self):
        self.window.lock("manual")
        self.assertIs(self.window.root_stack.currentWidget(), self.window.lock_panel)
        self.assertIsNone(self.db.cipher)
        self.assertEqual(self.window.session.state, AuthState.LOCKED)

        index_before = self.window.stack.currentIndex()
        self.assertFalse(self.window.navigate(2))
        self.assertFalse(self.window.refresh_all())
        self.assertEqual(self.window.stack.currentIndex(), index_before)

        panel = self.window.lock_panel
        panel.username_edit.setText("我")
        panel.password_edit.setText("wrong-password")
        panel.submit()
        self.assertIsNone(self.db.cipher)
        self.assertFalse(self.window.ensure_unlocked())

        panel.password_edit.setText(PASSWORD)
        panel.submit()
        self.assertTrue(self.window.ensure_unlocked())
        self.assertIsNotNone(self.db.cipher)
        self.assertEqual(self.window.root_stack.currentIndex(), 0)

    def test_idle_timeout_enters_expired_state(self):
        self.window.session.idle_timeout_ms = 1
        self.window.session.last_active_ms = 0
        self.assertTrue(self.window._check_idle())
        self.assertEqual(self.window.session.state, AuthState.EXPIRED)
        self.assertEqual(self.window.lock_panel.mode, "expired")
        self.assertIsNone(self.db.cipher)

    def test_sign_out_returns_to_login_without_deleting_data(self):
        self.window.sign_out()
        self.assertEqual(self.window.session.state, AuthState.SIGNED_OUT)
        self.assertEqual(self.window.lock_panel.mode, "signed_out")
        self.assertEqual(self.db.get("SELECT COUNT(*) AS n FROM auth_account")["n"], 1)


if __name__ == "__main__":
    unittest.main()
