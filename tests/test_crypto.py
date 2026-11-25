import os
import sys
import tempfile
import unittest
from pathlib import Path

from xiangye.data.crypto import CryptoError, FieldCipher
from xiangye.data.keyring import DpapiKeyProvider, KeyUnavailableError


class FieldCipherTest(unittest.TestCase):
    def setUp(self):
        self.cipher = FieldCipher(os.urandom(32))

    def test_text_roundtrip(self):
        token = self.cipher.encrypt_text("txn", "remark", "午饭 18 元")
        self.assertTrue(token.startswith("v1."))
        self.assertNotIn("午饭", token)
        self.assertEqual(self.cipher.decrypt_text("txn", "remark", token), "午饭 18 元")

    def test_nonce_randomized(self):
        a = self.cipher.encrypt_text("txn", "category_name", "餐饮")
        b = self.cipher.encrypt_text("txn", "category_name", "餐饮")
        self.assertNotEqual(a, b)
        self.assertEqual(self.cipher.decrypt_text("txn", "category_name", a), "餐饮")

    def test_aad_binding_blocks_column_swap(self):
        token = self.cipher.encrypt_text("txn", "category_name", "餐饮")
        with self.assertRaises(CryptoError):
            self.cipher.decrypt_text("txn", "remark", token)

    def test_tamper_detected(self):
        token = self.cipher.encrypt_text("txn", "remark", "hello")
        tampered = token[:-3] + ("AAA" if not token.endswith("AAA") else "BBB")
        with self.assertRaises(CryptoError):
            self.cipher.decrypt_text("txn", "remark", tampered)

    def test_wrong_key_fails(self):
        token = self.cipher.encrypt_text("txn", "remark", "hello")
        other = FieldCipher(os.urandom(32))
        with self.assertRaises(CryptoError):
            other.decrypt_text("txn", "remark", token)

    def test_int_roundtrip_and_invalid(self):
        token = self.cipher.encrypt_int("txn", "amount_cents", 392)
        self.assertEqual(self.cipher.decrypt_int("txn", "amount_cents", token), 392)
        with self.assertRaises(CryptoError):
            self.cipher.decrypt_text("txn", "amount_cents", "not-a-token")

    def test_none_passthrough(self):
        self.assertIsNone(self.cipher.encrypt_text("txn", "remark", None))
        self.assertIsNone(self.cipher.decrypt_text("txn", "remark", None))


@unittest.skipUnless(sys.platform == "win32", "DPAPI 仅在 Windows 可用")
class DpapiKeyProviderTest(unittest.TestCase):
    def test_create_and_reload_same_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = DpapiKeyProvider(Path(tmp))
            first = provider.get_key()
            self.assertEqual(len(first), 32)
            self.assertTrue(provider.path.exists())

            second = DpapiKeyProvider(Path(tmp)).get_key()
            self.assertEqual(first, second)

    def test_corrupted_file_raises_not_rebuilds(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = DpapiKeyProvider(Path(tmp))
            provider.get_key()
            provider.path.write_bytes(b"broken")
            with self.assertRaises(KeyUnavailableError):
                DpapiKeyProvider(Path(tmp)).get_key()
            self.assertTrue(provider.path.exists(), "失败时不得删除或重建密钥文件")


if __name__ == "__main__":
    unittest.main()
