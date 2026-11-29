"""向野 · Windows 桌面版入口。

用法：
  python run.py                     正常启动
  python run.py --selftest          离屏自检（截图 + 日志），用于打包验证
  python run.py --data-dir D:\\data  指定数据目录
"""

import argparse
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SELFTEST_USER = "selftest"
SELFTEST_PASSWORD = "selftest-passphrase"
SELFTEST_SYNC_PASS = "selftest-sync-passphrase"
SELFTEST_IDEAS = [
    ("把「少即是多」落到本周的专注安排", "https://example.com/focus"),
    ("一篇讲时间账本的文章", "https://example.com/time"),
    ("远程办公的边界感", ""),
    ("如何给习惯做减法", "https://example.com/habit"),
    ("读完这篇再决定要不要换工具", "https://example.com/tools"),
]


def run_inspiration_selftest(app, window, shots_dir: Path, report: dict) -> None:
    """真实渲染：折叠卡、展开、手动粘贴、今天做一件、灵感库、F1。"""
    from xiangye.data.repositories.inspiration import (
        find_saved_by_url,
        list_tasks,
    )
    from xiangye.ui.inspiration import (
        InspirationLibraryDialog,
        InspirationTaskDialog,
        ManualPasteDialog,
        SourceSettingsDialog,
    )
    from xiangye.inspiration import FetchReport, SourceResult
    from xiangye.ui.shortcuts import ShortcutHelpDialog

    page = window.pages["今日"]
    page.reload()
    window.navigate(0)
    app.processEvents()
    shot = shots_dir / "insp-1-today-collapsed.png"
    window.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    report["inspiration_card"] = page.insp_list.count() == 3

    page._toggle_inspiration()
    app.processEvents()
    shot = shots_dir / "insp-2-today-expanded.png"
    window.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    report["inspiration_expanded"] = page.insp_list.count() == len(SELFTEST_IDEAS)

    dialog = ManualPasteDialog(window.db, window.now_ms, window)
    dialog.show()
    dialog.text.setPlainText("selftest 新条目 | https://example.com/new")
    app.processEvents()
    shot = shots_dir / "insp-3-paste.png"
    dialog.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    dialog.close()

    page._save_item(0)
    saved = find_saved_by_url(window.db, SELFTEST_IDEAS[0][1])
    report["inspiration_saved"] = saved is not None

    task_dialog = InspirationTaskDialog(
        window.db,
        SELFTEST_IDEAS[0][0],
        page._today(),
        window.now_ms,
        saved_id=saved.id if saved else None,
        parent=window,
    )
    task_dialog.show()
    app.processEvents()
    shot = shots_dir / "insp-4-task-dialog.png"
    task_dialog.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    task_dialog._submit()
    task = task_dialog.task
    task_dialog.close()
    report["inspiration_task"] = bool(
        task is not None and len(list_tasks(window.db, page._today())) >= 1
    )

    page.reload()
    app.processEvents()
    shot = shots_dir / "insp-5-today-with-task.png"
    window.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    report["inspiration_tasks_visible"] = page.insp_tasks_box.count() >= 1

    library = InspirationLibraryDialog(
        window.db, page._today(), window.now_ms, window
    )
    library.show()
    app.processEvents()
    shot = shots_dir / "insp-6-library.png"
    library.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    report["inspiration_library"] = library.list.count() >= 1
    library.close()

    shortcuts = ShortcutHelpDialog(window)
    shortcuts.show()
    app.processEvents()
    shot = shots_dir / "insp-7-shortcuts.png"
    shortcuts.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    report["shortcut_sheet"] = shortcuts.table.rowCount() >= 10
    shortcuts.close()

    sources = SourceSettingsDialog(window.db, window.now_ms, window)
    sources.show()
    app.processEvents()
    shot = shots_dir / "insp-8-sources.png"
    sources.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    report["source_settings"] = len(sources._boxes) == 4 and sum(
        1 for _source_id, box in sources._boxes if box.isChecked()
    ) == 2
    sources.close()

    before = page.insp_list.count()
    page._on_fetch_done(
        FetchReport([SourceResult("v2ex-hot", "V2EX 热门", [], "timeout")])
    )
    app.processEvents()
    shot = shots_dir / "insp-9-offline.png"
    window.grab().save(str(shot))
    report["screenshots"].append(str(shot))
    report["degrade_keeps_cache"] = (
        page.insp_list.count() == before
        and page.insp_status.text().startswith("离线")
    )
    page.reload()


def parse_args():
    parser = argparse.ArgumentParser(description="向野 · 本地成长记录")
    parser.add_argument("--data-dir", help="数据目录（默认 %%LOCALAPPDATA%%\\Xiangye）")
    parser.add_argument("--selftest", action="store_true", help="离屏自检并退出")
    return parser.parse_args()


def seed_demo(db, tz: int, now: int) -> None:
    """自检专用：写入一组合乎真实的数据，便于截图与闭环验证。"""
    from xiangye.core.config.rates import DEFAULT_RATES
    from xiangye.core.dates import add_days, local_date_of
    from xiangye.core.timer.focus_machine import apply_focus_event, create_session
    from xiangye.data.ids import new_id
    from xiangye.data.repositories.habits import list_habits
    from xiangye.data.repositories.ledger import list_rules
    from xiangye.data.repositories.sessions import insert_session, save_session
    from xiangye.data.services.entry import checkin_habit, quick_entry
    from xiangye.data.services.seed import seed_preset_template
    from xiangye.data.services.settle import settle_focus_session

    if list_habits(db):
        return

    seed_preset_template(db, now, "exam")
    habits = list_habits(db)
    rules = list_rules(db)
    today = local_date_of(now, tz)

    if habits:
        checkin_habit(db, habits[0].id, today, now - 10 * 60_000, rules, DEFAULT_RATES)

    quick_entry(
        db,
        amount_cents=1850,
        now_ms=now - 60 * 60_000,
        tz_offset_minutes=tz,
        category_id="c-food",
        category_name="餐饮",
        remark="午饭",
    )
    quick_entry(
        db,
        amount_cents=4200,
        now_ms=now - 2 * 24 * 60 * 60_000,
        tz_offset_minutes=tz,
        category_id="c-fun",
        category_name="娱乐",
        is_impulse=True,
        remark="临时起意",
    )

    start = now - 47 * 60_000
    session = create_session(
        {
            "id": new_id("fs", start),
            "now_ms": start,
            "elapsed_ms": int(time.monotonic() * 1000) - 47 * 60_000,
            "template_id": habits[0].template_id if habits else None,
            "habit_id": habits[0].id if habits else None,
        }
    )
    insert_session(db, session)
    session = apply_focus_event(session, {"type": "REQUEST_END", "at_ms": now - 5 * 60_000})
    save_session(db, session)
    settle_focus_session(
        db,
        session_id=session.id,
        end_ms=now - 5 * 60_000,
        now_ms=now,
        tz_offset_minutes=tz,
        rules=rules,
        rates=DEFAULT_RATES,
    )
    _ = add_days(today, 0)


def run_auth_selftest(app, service, session, shots_dir: Path, report: dict):
    """离屏渲染登录/设置密码/错误态，并程序化完成一次真实登录。"""
    from xiangye.ui.auth import AuthPanel

    shots_dir.mkdir(parents=True, exist_ok=True)

    def shot(panel, name: str) -> None:
        panel.resize(560, 620)
        panel.show()
        app.processEvents()
        target = shots_dir / name
        if not panel.grab().save(str(target)):
            raise RuntimeError(f"截图失败：{target}")
        report["screenshots"].append(str(target))

    key = None
    if service.state() == "setup":
        panel = AuthPanel(service, session, mode="setup")
        shot(panel, "auth-1-setup.png")
        panel.username_edit.setText(SELFTEST_USER)
        panel.password_edit.setText("123")
        panel.confirm_edit.setText("123")
        panel.submit()
        app.processEvents()
        shot(panel, "auth-2-setup-error.png")
        panel.password_edit.setText(SELFTEST_PASSWORD)
        panel.confirm_edit.setText(SELFTEST_PASSWORD)
        panel.submit()
        app.processEvents()
        key = panel.last_key
        panel.close()

    panel = AuthPanel(service, session, mode="login")
    shot(panel, "auth-3-login.png")
    panel.username_edit.setText(SELFTEST_USER)
    panel.password_edit.setText("wrong-password-for-selftest")
    panel.submit()
    app.processEvents()
    shot(panel, "auth-4-wrong-password.png")
    panel.password_edit.setText(SELFTEST_PASSWORD)
    panel.submit()
    app.processEvents()
    key = panel.last_key or key
    panel.close()
    return key, SELFTEST_USER


def run_sync_selftest(app, window, data_dir: Path, shots_dir: Path, report: dict) -> None:
    """真实渲染同步设置与冲突裁决；同时验证一次上传与错误口令只提示。"""
    from xiangye.sync import SyncConfig, SyncError
    from xiangye.sync.package import read_package
    from xiangye.ui.sync import SyncDialog

    service = window.sync_service
    if service is None:
        report["sync"] = "disabled"
        return
    remote = Path(data_dir) / "sync-remote"
    service.save_config(
        SyncConfig(kind="local", path=str(remote)), SELFTEST_SYNC_PASS, remember=True
    )

    db = window.db
    row = db.get("SELECT id FROM txn ORDER BY created_at LIMIT 1")
    if row is not None:
        remote_record = {"id": row["id"], "_note": "selftest 远端修改"}
        token = db.cipher.encrypt_text(
            "sync_conflict", "remote_json", json.dumps(remote_record, ensure_ascii=False)
        )
        db.run(
            "INSERT OR REPLACE INTO sync_conflict (table_name, record_id, remote_json, "
            "local_updated, remote_updated, created_at) VALUES (?,?,?,?,?,?)",
            ["txn", row["id"], token, window.now_ms() - 60_000, window.now_ms(), window.now_ms()],
        )

    dialog = SyncDialog(service, window)
    dialog.resize(680, 860)
    dialog.show()
    app.processEvents()
    target = shots_dir / "sync-1-settings.png"
    dialog.grab().save(str(target))
    report["screenshots"].append(str(target))
    report["sync_conflicts_visible"] = dialog.table.rowCount() >= 1

    dialog.pass_edit.setText(SELFTEST_SYNC_PASS)
    dialog._start_sync()
    app.processEvents()
    target = shots_dir / "sync-2-done.png"
    dialog.grab().save(str(target))
    report["screenshots"].append(str(target))

    package_path = remote / "xiangye-sync.bin"
    report["sync_uploaded"] = package_path.exists()
    if report["sync_uploaded"]:
        package = read_package(package_path.read_bytes(), SELFTEST_SYNC_PASS)
        report["sync_roundtrip"] = bool(package.tables.get("txn"))
    before = package_path.read_bytes() if report["sync_uploaded"] else b""
    try:
        service.sync(passphrase="wrong-selftest-sync-pass")
        report["sync_wrong_pass_blocked"] = False
    except SyncError as exc:
        report["sync_wrong_pass_blocked"] = bool(
            exc.code == "wrong_passphrase"
            and (package_path.read_bytes() if package_path.exists() else b"") == before
        )
    dialog.close()


def run_selftest(app, window, log_path: Path, shots_dir: Path, report: dict) -> None:
    from PyQt5.QtCore import QTimer

    from xiangye.ui.main_window import NAV_ITEMS

    def capture() -> None:
        try:
            from xiangye.data.repositories.inspiration import cache_manual_items

            shots_dir.mkdir(parents=True, exist_ok=True)
            cache_manual_items(window.db, SELFTEST_IDEAS, window.now_ms())
            window.pages["今日"].reload()
            for index, name in enumerate(NAV_ITEMS):
                window.navigate(index)
                app.processEvents()
                target = shots_dir / f"{index + 1}-{name}.png"
                if not window.grab().save(str(target)):
                    raise RuntimeError(f"截图失败：{target}")
                report["pages"].append(name)
                report["screenshots"].append(str(target))
            settings_page = window.pages["设置"]
            settings_page.verticalScrollBar().setValue(
                settings_page.verticalScrollBar().maximum()
            )
            app.processEvents()
            security_shot = shots_dir / "7b-设置-安全.png"
            window.grab().save(str(security_shot))
            report["screenshots"].append(str(security_shot))
            report["window"] = [window.width(), window.height()]

            run_inspiration_selftest(app, window, shots_dir, report)
            run_sync_selftest(app, window, shots_dir.parent, shots_dir, report)

            from xiangye.data.repositories.ledger import (
                list_reminders,
                list_rules,
                restore_rule,
                soft_delete_rule,
                upsert_reminder,
            )
            from xiangye.ui.dialogs import QuickEntryDialog
            from xiangye.ui.manage import ManageDialog

            rules = list_rules(window.db, only_enabled=False)
            victim = rules[-1] if rules else None
            if victim is not None:
                soft_delete_rule(window.db, victim.id, window.now_ms())
            window.navigate(5)
            app.processEvents()
            shot = shots_dir / "mgmt-1-rules.png"
            window.grab().save(str(shot))
            report["screenshots"].append(str(shot))
            archived = [
                rule
                for rule in list_rules(
                    window.db, only_enabled=False, include_deleted=True
                )
                if rule.deleted_at
            ]
            report["rule_soft_delete"] = victim is not None and any(
                rule.id == victim.id for rule in archived
            )
            if victim is not None:
                restore_rule(window.db, victim.id, window.now_ms())
            window.pages["规则"].reload()
            report["rule_restore"] = victim is None or all(
                rule.deleted_at is None for rule in list_rules(window.db, only_enabled=False)
            )

            quick = QuickEntryDialog(
                window.db, window.settings.tz_offset_minutes, window
            )
            quick.show()
            app.processEvents()
            shot = shots_dir / "mgmt-2-quick-entry.png"
            quick.grab().save(str(shot))
            report["screenshots"].append(str(shot))
            report["paired_tags"] = (
                len(quick._tag_chips) >= 4
                and len({chip.text() for chip in quick._tag_chips}) == len(quick._tag_chips)
            )
            if quick._tag_chips:
                quick._tag_chips[0].click()
                report["paired_tags"] = report["paired_tags"] and (
                    quick._impulse_side == "impulse"
                )

            quick._set_amount("20")
            quick._apply_delta(10)
            quick._apply_delta(1)
            report["quick_amount_adjust"] = quick.amount.text() == "31.00"
            snack = next(
                (
                    chip
                    for chip in quick._leaf_chips
                    if chip.property("category_id") == "food.snack"
                ),
                None,
            )
            if snack is not None:
                snack.click()
            app.processEvents()
            shot = shots_dir / "mgmt-2b-categories.png"
            quick.grab().save(str(shot))
            report["screenshots"].append(str(shot))
            report["two_level_category"] = bool(
                snack is not None
                and quick._category_id == "food.snack"
                and len(quick._leaf_chips) == 4
            )
            quick._save()

            from xiangye.data.repositories.ledger import list_recent_txns

            latest = list_recent_txns(window.db, 1)
            report["category_entry_saved"] = bool(
                latest
                and latest[0].amount_cents == 3100
                and latest[0].category_id == "food.snack"
            )

            window.navigate(2)
            app.processEvents()
            shot = shots_dir / "mgmt-2c-ledger.png"
            window.grab().save(str(shot))
            report["screenshots"].append(str(shot))

            window.navigate(3)
            app.processEvents()
            report_page = window.pages["周报"]
            report_page.reload()
            app.processEvents()
            report_page.verticalScrollBar().setValue(0)
            window.resize(1180, 1050)
            app.processEvents()
            shot = shots_dir / "mgmt-6-report.png"
            window.grab().save(str(shot))
            report["screenshots"].append(str(shot))
            window.resize(1180, 800)
            app.processEvents()
            from xiangye.data.services.report import load_weekly_report

            weekly = load_weekly_report(
                window.db,
                window.pages["周报"].week_start,
                window.settings.tz_offset_minutes,
                window.settings.week_budget_cents,
            )
            category_names = [item["category_name"] for item in weekly.metrics.categories]
            report["report_category_structure"] = "食品" in category_names and all(
                name in ("食品", "出行", "学习", "日用", "娱乐", "其他")
                for name in category_names
            )

            window.navigate(1)
            app.processEvents()
            shot = shots_dir / "mgmt-3-focus.png"
            window.grab().save(str(shot))
            report["screenshots"].append(str(shot))
            focus_page = window.pages["专注"]
            report["focus_plan"] = (
                focus_page.start_button.objectName() == "primaryHero"
                and focus_page.target_spin.value() > 0
                and focus_page.suggest_box.count() >= 2
            )

            manage = ManageDialog(window.db, window.now_ms, window)
            manage.show()
            app.processEvents()
            shot = shots_dir / "mgmt-4-manage.png"
            manage.grab().save(str(shot))
            report["screenshots"].append(str(shot))
            report["manage_dialog"] = manage.content.count() >= 5
            manage.close()

            upsert_reminder(
                window.db,
                {
                    "kind": "focus.target",
                    "severity": "normal",
                    "ref_type": "focus_session",
                    "ref_id": "selftest-focus",
                    "title": "到了这一轮的目标时长",
                    "body": "已专注约 45 分钟，可以结束，也可以继续。",
                    "period_key": "target",
                },
                window.now_ms(),
            )
            window.navigate(4)
            app.processEvents()
            shot = shots_dir / "mgmt-5-inbox.png"
            window.grab().save(str(shot))
            report["screenshots"].append(str(shot))
            report["focus_reminder_inbox"] = any(
                "目标时长" in reminder.title
                for reminder in list_reminders(window.db)
            )

            window.lock("manual")
            app.processEvents()
            locked_shot = shots_dir / "auth-5-locked-window.png"
            window.grab().save(str(locked_shot))
            report["screenshots"].append(str(locked_shot))
            report["locked_guard"] = bool(not window.ensure_unlocked())
            report["locked_cipher_dropped"] = window.db.cipher is None

            panel = window.lock_panel
            panel.username_edit.setText(SELFTEST_USER)
            panel.password_edit.setText(SELFTEST_PASSWORD)
            panel.submit()
            app.processEvents()
            report["unlock_ok"] = bool(window.ensure_unlocked() and window.db.cipher is not None)
            report["ok"] = bool(
                report["locked_guard"]
                and report["locked_cipher_dropped"]
                and report["unlock_ok"]
                and report.get("sync_uploaded")
                and report.get("sync_roundtrip")
                and report.get("sync_wrong_pass_blocked")
                and report.get("sync_conflicts_visible")
                and report.get("inspiration_card")
                and report.get("inspiration_expanded")
                and report.get("inspiration_saved")
                and report.get("inspiration_task")
                and report.get("inspiration_tasks_visible")
                and report.get("inspiration_library")
                and report.get("shortcut_sheet")
                and report.get("source_settings")
                and report.get("degrade_keeps_cache")
                and report.get("rule_soft_delete")
                and report.get("rule_restore")
                and report.get("paired_tags")
                and report.get("quick_amount_adjust")
                and report.get("two_level_category")
                and report.get("category_entry_saved")
                and report.get("report_category_structure")
                and report.get("focus_plan")
                and report.get("manage_dialog")
                and report.get("focus_reminder_inbox")
            )
        except Exception:  # noqa: BLE001 - 自检需要把异常写进日志
            report["error"] = traceback.format_exc()
        finally:
            log_path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            app.exit(0 if report["ok"] else 1)

    QTimer.singleShot(900, capture)


def _is_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-probe"
        probe.write_bytes(b"1")
        try:
            probe.unlink()
        except OSError:
            pass
        return True
    except OSError:
        return False


def resolve_data_dir(explicit) -> Path:
    """按可写性挑选数据目录，避免因历史 ACL 残留导致双击无法启动。

    顺序：显式指定 → %LOCALAPPDATA%\\Xiangye → %APPDATA%\\Xiangye → 程序目录\\userdata。
    """
    if explicit:
        return Path(explicit)
    from xiangye.data.keyring import default_data_dir

    candidates = [default_data_dir()]
    roaming = os.environ.get("APPDATA")
    if roaming:
        candidates.append(Path(roaming) / "Xiangye")
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else ROOT
    candidates.append(base / "userdata")

    for path in candidates:
        if _is_writable(path):
            return path
    return candidates[0]


def main() -> int:
    args = parse_args()
    if args.selftest:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox

    from xiangye import __version__
    from xiangye.auth.service import AuthService
    from xiangye.auth.session import AuthSession
    from xiangye.core.dates import local_date_of
    from xiangye.data.crypto import FieldCipher
    from xiangye.data.db import open_database
    from xiangye.data.keyring import DpapiKeyProvider
    from xiangye.data.services.boot import load_settings, recover_on_launch
    from xiangye.data.services.inbox import sweep_inbox
    from xiangye.ui.main_window import MainWindow
    from xiangye.ui.theme import apply_theme

    if args.selftest and not args.data_dir:
        data_dir = Path(tempfile.mkdtemp(prefix="xiangye-selftest-"))
    else:
        data_dir = resolve_data_dir(args.data_dir)

    app = QApplication(sys.argv[:1])
    apply_theme(app)

    log_path = data_dir / "selftest.json"
    report = {"ok": False, "pages": [], "screenshots": []}

    def fail(title: str, message: str) -> int:
        if args.selftest:
            report["error"] = message
            try:
                log_path.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except OSError:
                pass
        else:
            QMessageBox.critical(None, title, message)
        return 2

    # 先开库（不带字段密钥），读出账号记录；解锁后再设置 cipher。
    try:
        db = open_database(data_dir / "xiangye.db", None)
    except Exception as exc:  # noqa: BLE001 - 打不开库要给出可读原因，而不是崩溃弹窗
        return fail(
            "无法打开数据",
            f"无法打开数据库。\n数据目录：{data_dir}\n详情：{exc}",
        )

    service = AuthService(data_dir, db, DpapiKeyProvider(data_dir))
    session = AuthSession()
    if service.state() == "setup":
        session.require_setup()
    else:
        session.signed_out(service.default_username())

    if args.selftest:
        key, username = run_auth_selftest(app, service, session, data_dir / "shots", report)
    else:
        from xiangye.ui.auth import AuthDialog

        dialog = AuthDialog(service, session)
        if dialog.exec_() != QDialog.Accepted:
            db.close()
            return 0
        key, username = dialog.key, dialog.username

    if not key:
        return fail("无法登录", "登录未完成，程序不会打开数据。")

    db.cipher = FieldCipher(key)
    now = int(time.time() * 1000)
    session.activate(key, username, now)

    settings = load_settings(db)
    recover_on_launch(db, now)
    today = local_date_of(now, settings.tz_offset_minutes)
    sweep_inbox(
        db,
        today,
        now,
        settings.tz_offset_minutes,
        settings.week_budget_cents,
        settings.focus_goal_ms,
    )
    if args.selftest:
        seed_demo(db, settings.tz_offset_minutes, now)

    window = MainWindow(
        db,
        settings,
        data_dir,
        __version__,
        auth_service=service,
        auth_session=session,
    )
    window.show()

    if not args.selftest:
        from xiangye.data.keyring import default_data_dir

        if data_dir.resolve() != default_data_dir().resolve():
            window.status(f"当前账户不可写用户数据目录，数据保存在：{data_dir}")

    if args.selftest:
        run_selftest(app, window, log_path, data_dir / "shots", report)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
