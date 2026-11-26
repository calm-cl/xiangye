"""加密文件同步：往返、冲突、口令错误、半包、版本不兼容、原子替换。"""

import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

from xiangye.data.crypto import FieldCipher
from xiangye.data.db import Database
from xiangye.sync.merge import conflict_count, list_conflicts, resolve_conflict
from xiangye.sync.package import MAGIC, SyncError, create_package, read_package
from xiangye.sync.service import SyncConfig, SyncService
from xiangye.sync.targets import LocalDirTarget

SYNC_PASS = "shared-sync-passphrase"


class Clock:
    def __init__(self, start: int = 1_763_600_000_000):
        self.now = start

    def __call__(self) -> int:
        return self.now

    def advance(self, ms: int) -> None:
        self.now += ms


def make_db(directory: Path, key: bytes) -> Database:
    db = Database(str(directory / "xiangye.db"))
    db.migrate()
    db.cipher = FieldCipher(key)
    return db


def add_txn(db: Database, record_id: str, amount: int, remark: str, updated_at: int) -> None:
    cipher = db.cipher
    db.run(
        "INSERT INTO txn (id, amount_cents, type, occurred_at, local_date, created_at, "
        "updated_at, remark) VALUES (?,?,?,?,?,?,?,?)",
        [
            record_id,
            cipher.encrypt_int("txn", "amount_cents", amount),
            "expense",
            updated_at,
            "2026-11-25",
            updated_at,
            updated_at,
            cipher.encrypt_text("txn", "remark", remark),
        ],
    )


def update_txn(db: Database, record_id: str, remark: str, updated_at: int) -> None:
    cipher = db.cipher
    db.run(
        "UPDATE txn SET remark = ?, updated_at = ? WHERE id = ?",
        [cipher.encrypt_text("txn", "remark", remark), updated_at, record_id],
    )


def read_txn(db: Database, record_id: str):
    row = db.get("SELECT * FROM txn WHERE id = ?", [record_id])
    if row is None:
        return None
    cipher = db.cipher
    return {
        "amount": cipher.decrypt_int("txn", "amount_cents", row["amount_cents"]),
        "remark": cipher.decrypt_text("txn", "remark", row["remark"]),
        "updated_at": row["updated_at"],
    }


def mutate_header(data: bytes, **changes) -> bytes:
    header_len = struct.unpack(">I", data[len(MAGIC) : len(MAGIC) + 4])[0]
    start = len(MAGIC) + 4
    header = json.loads(data[start : start + header_len])
    header.update(changes)
    new_header = json.dumps(header, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return MAGIC + struct.pack(">I", len(new_header)) + new_header + data[start + header_len :]


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.remote = self.root / "remote"
        self.remote.mkdir()
        self.clock = Clock()
        self.a_dir = self.root / "a"
        self.b_dir = self.root / "b"
        self.a_dir.mkdir()
        self.b_dir.mkdir()
        self.a_key = os.urandom(32)
        self.b_key = os.urandom(32)
        self.a_db = make_db(self.a_dir, self.a_key)
        self.b_db = None

    def tearDown(self):
        self.a_db.close()
        if self.b_db is not None:
            self.b_db.close()
        self.tmp.cleanup()

    def _config(self) -> SyncConfig:
        return SyncConfig(kind="local", path=str(self.remote))

    def _service_a(self) -> SyncService:
        service = SyncService(self.a_db, now_fn=self.clock)
        service.save_config(self._config(), SYNC_PASS, remember=True)
        return service

    def _service_b(self) -> SyncService:
        assert self.b_db is not None
        service = SyncService(self.b_db, now_fn=self.clock)
        service.save_config(self._config(), SYNC_PASS, remember=True)
        return service

    def _open_b(self) -> SyncService:
        self.b_db = make_db(self.b_dir, self.b_key)
        return self._service_b()

    def test_two_data_dirs_roundtrip_reencrypts_with_local_key(self):
        add_txn(self.a_db, "t-a", 1850, "午饭", 1000)
        service_a = self._service_a()
        result_a = service_a.sync()
        self.assertGreater(result_a.uploaded_bytes, 0)
        self.assertGreater((self.remote / "xiangye-sync.bin").stat().st_size, 0)

        service_b = self._open_b()
        result_b = service_b.sync()
        self.assertEqual(result_b.merge.inserted, 1)
        self.assertEqual(read_txn(self.b_db, "t-a")["amount"], 1850)
        self.assertEqual(read_txn(self.b_db, "t-a")["remark"], "午饭")

        # 往返后 A 不应产生冲突，也不该重复
        result_a2 = service_a.sync()
        self.assertEqual(result_a2.merge.inserted, 0)
        self.assertEqual(result_a2.merge.conflicts, [])

    def test_conflicting_edits_are_visible_and_local_is_kept(self):
        add_txn(self.a_db, "t-b", 5000, "原始", self.clock.now)
        service_a = self._service_a()
        service_a.sync()

        service_b = self._open_b()
        service_b.sync()

        self.clock.advance(10_000)
        update_txn(self.a_db, "t-b", "A 的修改", self.clock.now)
        service_a.sync()

        self.clock.advance(10_000)
        update_txn(self.b_db, "t-b", "B 的修改", self.clock.now)
        result = service_b.sync()

        self.assertEqual(len(result.merge.conflicts), 1)
        self.assertEqual(read_txn(self.b_db, "t-b")["remark"], "B 的修改")
        conflicts = list_conflicts(self.b_db)
        self.assertEqual(conflicts[0]["table_name"], "txn")
        self.assertEqual(conflict_count(self.b_db), 1)

        resolve_conflict(self.b_db, "txn", "t-b", "remote")
        self.assertEqual(read_txn(self.b_db, "t-b")["remark"], "A 的修改")
        self.assertEqual(conflict_count(self.b_db), 0)

    def test_wrong_passphrase_does_not_change_anything(self):
        add_txn(self.a_db, "t-c", 100, "A", 1000)
        service_a = self._service_a()
        service_a.sync()
        before = (self.remote / "xiangye-sync.bin").read_bytes()

        self.b_db = make_db(self.b_dir, self.b_key)
        service_b = SyncService(self.b_db, now_fn=self.clock)
        service_b.save_config(self._config(), "another-passphrase", remember=True)
        with self.assertRaises(SyncError) as ctx:
            service_b.sync()
        self.assertEqual(ctx.exception.code, "wrong_passphrase")
        self.assertIsNone(read_txn(self.b_db, "t-c"))
        self.assertEqual((self.remote / "xiangye-sync.bin").read_bytes(), before)

    def test_half_package_is_rejected_without_overwrite(self):
        add_txn(self.a_db, "t-d", 300, "A", 1000)
        self._service_a().sync()
        path = self.remote / "xiangye-sync.bin"
        full = path.read_bytes()
        path.write_bytes(full[: len(full) // 2])

        self.b_db = make_db(self.b_dir, self.b_key)
        service_b = self._service_b()
        with self.assertRaises(SyncError) as ctx:
            service_b.sync()
        self.assertIn(ctx.exception.code, ("corrupt", "not_package"))
        self.assertIsNone(read_txn(self.b_db, "t-d"))
        self.assertEqual(path.read_bytes(), full[: len(full) // 2])

    def test_soft_delete_tombstone_propagates(self):
        add_txn(self.a_db, "t-del", 900, "将删除", self.clock.now - 1000)
        service_a = self._service_a()
        service_a.sync()

        service_b = self._open_b()
        service_b.sync()
        self.assertIsNotNone(read_txn(self.b_db, "t-del"))

        self.clock.advance(10_000)
        self.a_db.run(
            "UPDATE txn SET deleted_at = ?, updated_at = ? WHERE id = ?",
            [self.clock.now, self.clock.now, "t-del"],
        )
        service_a.sync()
        service_b.sync()
        row = self.b_db.get("SELECT deleted_at FROM txn WHERE id = ?", ["t-del"])
        self.assertIsNotNone(row["deleted_at"])

    def test_empty_library_first_upload(self):
        service_a = self._service_a()
        result = service_a.sync()
        self.assertEqual(result.merge.inserted, 0)
        data = (self.remote / "xiangye-sync.bin").read_bytes()
        package = read_package(data, SYNC_PASS)
        self.assertEqual(package.tables["txn"], [])

        service_b = self._open_b()
        result_b = service_b.sync()
        self.assertEqual(result_b.merge.inserted, 0)
        self.assertEqual(result_b.merge.conflicts, [])

    def test_incompatible_version_and_mode(self):
        tables = {"txn": []}
        good = create_package(tables, SYNC_PASS, 1000)
        read_package(good, SYNC_PASS)

        with self.assertRaises(SyncError) as ctx:
            read_package(mutate_header(good, v=99), SYNC_PASS)
        self.assertEqual(ctx.exception.code, "incompatible")

        with self.assertRaises(SyncError) as ctx:
            read_package(mutate_header(good, mode="delta"), SYNC_PASS)
        self.assertEqual(ctx.exception.code, "incompatible")

        future = create_package(tables, SYNC_PASS, 1000, schema=99)
        with self.assertRaises(SyncError) as ctx:
            read_package(future, SYNC_PASS)
        self.assertEqual(ctx.exception.code, "incompatible")

    def test_credentials_are_encrypted_and_not_in_meta(self):
        service = SyncService(self.a_db, now_fn=self.clock)
        config = SyncConfig(kind="webdav", url="https://example.test/dav", username="u", password="p@ss")
        service.save_config(config, "sync-secret", remember=True)
        token = self.a_db.get_meta("sync_config_enc")
        self.assertNotIn("p@ss", token)
        self.assertNotIn("example.test", token)
        loaded = service.load_config()
        self.assertEqual(loaded.password, "p@ss")
        self.assertTrue(service.has_saved_passphrase())
        self.assertEqual(service.saved_passphrase(), "sync-secret")

    def test_locked_database_cannot_sync(self):
        self.a_db.cipher = None
        with self.assertRaises(SyncError) as ctx:
            SyncService(self.a_db).sync()
        self.assertEqual(ctx.exception.code, "locked")

    def test_cancelled_upload_keeps_previous_object_and_leaves_no_temp(self):
        target = LocalDirTarget(str(self.remote))
        target.upload(b"previous")
        calls = []

        def progress(phase, done, total):
            calls.append(done)

        def cancelled():
            return len(calls) >= 2

        with self.assertRaises(SyncError) as ctx:
            target.upload(b"x" * 300_000, progress=progress, cancelled=cancelled)
        self.assertEqual(ctx.exception.code, "cancelled")
        self.assertEqual(target.download(), b"previous")
        leftovers = [p.name for p in self.remote.iterdir() if ".tmp-" in p.name]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
