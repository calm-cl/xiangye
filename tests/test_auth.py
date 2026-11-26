"""登录与本地账号：KDF、失败锁定、改密、迁移、状态机。"""

import os
import tempfile
import unittest
from pathlib import Path

from xiangye.auth.errors import AuthError
from xiangye.auth.service import AuthService
from xiangye.auth.session import AuthSession, AuthState
from xiangye.data.crypto import FieldCipher
from xiangye.data.db import Database
from xiangye.data.repositories.auth import count_accounts, get_account

PASSWORD = "correct horse battery"
NEW_PASSWORD = "another long password"


class Clock:
    def __init__(self, start: int = 1_763_600_000_000):
        self.now = start

    def __call__(self) -> int:
        return self.now

    def advance(self, ms: int) -> None:
        self.now += ms


class FakeKeyProvider:
    """迁移测试用：替代 DPAPI，直接给出一把旧主密钥。"""

    def __init__(self, key: bytes):
        self.key = key

    def get_key(self) -> bytes:
        return self.key


class AuthServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.db = Database(str(self.data_dir / "xiangye.db"))
        self.db.migrate()
        self.clock = Clock()
        self.service = AuthService(
            self.data_dir, self.db, iterations=50_000, now_fn=self.clock
        )

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _insert_txn(self, cipher: FieldCipher) -> None:
        self.db.run(
            "INSERT INTO txn (id, amount_cents, type, occurred_at, local_date, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            ["t1", cipher.encrypt_int("txn", "amount_cents", 1850), "expense", 1, "2026-01-01", 1, 1],
        )

    def _read_txn(self, cipher: FieldCipher) -> int:
        row = self.db.get("SELECT amount_cents FROM txn WHERE id = ?", ["t1"])
        return cipher.decrypt_int("txn", "amount_cents", row["amount_cents"])

    def test_setup_creates_account_without_storing_password(self):
        key = self.service.setup("我", PASSWORD, PASSWORD)
        self.assertEqual(len(key), 32)
        account = get_account(self.db, "我")
        self.assertIsNotNone(account)
        self.assertNotIn(PASSWORD, account.wrapped_key)
        self.assertNotIn(PASSWORD, account.salt)
        self.assertGreaterEqual(account.kdf_iter, 10_000)
        self.assertEqual(self.service.login("我", PASSWORD), key)

    def test_wrong_password_returns_no_key_and_does_not_touch_data(self):
        self.service.setup("我", PASSWORD, PASSWORD)
        with self.assertRaises(AuthError) as ctx:
            self.service.login("我", "wrong-password")
        self.assertEqual(ctx.exception.code, "wrong_password")
        self.assertEqual(ctx.exception.remaining, 4)
        self.assertEqual(get_account(self.db, "我").failed_count, 1)
        self.assertIsNone(self.db.cipher)
        self.assertEqual(count_accounts(self.db), 1)

    def test_repeated_failures_lock_then_expire(self):
        self.service.setup("我", PASSWORD, PASSWORD)
        for _ in range(4):
            with self.assertRaises(AuthError) as ctx:
                self.service.login("我", "wrong-password")
            self.assertEqual(ctx.exception.code, "wrong_password")

        with self.assertRaises(AuthError) as ctx:
            self.service.login("我", "wrong-password")
        self.assertEqual(ctx.exception.code, "locked")
        self.assertGreater(ctx.exception.retry_after_ms, 0)

        # 锁定期间即使密码正确也拒绝
        with self.assertRaises(AuthError) as ctx:
            self.service.login("我", PASSWORD)
        self.assertEqual(ctx.exception.code, "locked")

        self.clock.advance(ctx.exception.retry_after_ms + 1)
        key = self.service.login("我", PASSWORD)
        self.assertEqual(len(key), 32)
        self.assertEqual(get_account(self.db, "我").failed_count, 0)
        self.assertEqual(get_account(self.db, "我").locked_until, 0)

    def test_change_password_keeps_old_ciphertext_readable(self):
        old_key = self.service.setup("我", PASSWORD, PASSWORD)
        old_cipher = FieldCipher(old_key)
        self._insert_txn(old_cipher)

        new_key = self.service.change_password("我", PASSWORD, NEW_PASSWORD, NEW_PASSWORD)
        self.assertEqual(new_key, old_key, "改密不得更换主密钥")

        with self.assertRaises(AuthError):
            self.service.login("我", PASSWORD)
        self.assertEqual(self.service.login("我", NEW_PASSWORD), old_key)
        self.assertEqual(self._read_txn(FieldCipher(new_key)), 1850)

    def test_migration_rewraps_existing_secret_and_keeps_data(self):
        legacy_key = os.urandom(32)
        self.service.legacy_key_path().write_bytes(b"dpapi-protected-blob")
        self._insert_txn(FieldCipher(legacy_key))

        service = AuthService(
            self.data_dir,
            self.db,
            key_provider=FakeKeyProvider(legacy_key),
            iterations=50_000,
            now_fn=self.clock,
        )
        key = service.setup("我", PASSWORD, PASSWORD)
        self.assertEqual(key, legacy_key)
        self.assertFalse(service.legacy_key_path().exists())
        backup = self.data_dir / "secret.bin.migrated"
        self.assertTrue(backup.exists())
        self.assertEqual(service.legacy_backup_path(), backup)
        self.assertEqual(self._read_txn(FieldCipher(key)), 1850)

        self.assertTrue(service.remove_legacy_backup())
        self.assertIsNone(service.legacy_backup_path())

    def test_missing_key_with_existing_data_refuses_setup(self):
        self._insert_txn(FieldCipher(os.urandom(32)))
        with self.assertRaises(AuthError) as ctx:
            self.service.setup("我", PASSWORD, PASSWORD)
        self.assertEqual(ctx.exception.code, "missing_key")
        self.assertEqual(count_accounts(self.db), 0)
        self.assertEqual(self.db.get("SELECT COUNT(*) AS n FROM txn")["n"], 1)

    def test_duplicate_username_rejected(self):
        self.service.setup("我", PASSWORD, PASSWORD)
        with self.assertRaises(AuthError) as ctx:
            self.service.setup("我", NEW_PASSWORD, NEW_PASSWORD)
        self.assertEqual(ctx.exception.code, "user_exists")


class AuthSessionTest(unittest.TestCase):
    def test_state_machine(self):
        key = os.urandom(32)
        session = AuthSession(idle_timeout_ms=1000)
        self.assertEqual(session.state, AuthState.SETUP)

        session.signed_out("我")
        self.assertEqual(session.state, AuthState.SIGNED_OUT)
        self.assertIsNone(session.key)

        session.activate(key, "我", 10_000)
        self.assertTrue(session.is_active)
        self.assertEqual(session.key, key)
        self.assertFalse(session.idle_expired(10_999))

        session.touch(11_500)
        self.assertFalse(session.idle_expired(12_400))
        self.assertTrue(session.idle_expired(12_501))

        session.lock(12_501, "idle")
        self.assertEqual(session.state, AuthState.EXPIRED)
        self.assertIsNone(session.key)

        session.activate(key, "我", 13_000)
        session.lock(13_000, "manual")
        self.assertEqual(session.state, AuthState.LOCKED)

        session.activate(key, "我", 14_000)
        session.sign_out()
        self.assertEqual(session.state, AuthState.SIGNED_OUT)
        self.assertIsNone(session.key)

    def test_rejects_bad_key_length(self):
        session = AuthSession()
        with self.assertRaises(ValueError):
            session.activate(b"short", "我", 1)


if __name__ == "__main__":
    unittest.main()
