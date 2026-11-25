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


def run_selftest(app, window, log_path: Path, shots_dir: Path) -> None:
    from PyQt5.QtCore import QTimer

    from xiangye.ui.main_window import NAV_ITEMS

    report = {"ok": False, "pages": [], "screenshots": []}

    def capture() -> None:
        try:
            shots_dir.mkdir(parents=True, exist_ok=True)
            for index, name in enumerate(NAV_ITEMS):
                window.navigate(index)
                app.processEvents()
                target = shots_dir / f"{index + 1}-{name}.png"
                if not window.grab().save(str(target)):
                    raise RuntimeError(f"截图失败：{target}")
                report["pages"].append(name)
                report["screenshots"].append(str(target))
            report["window"] = [window.width(), window.height()]
            report["ok"] = True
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

    from PyQt5.QtWidgets import QApplication, QMessageBox

    from xiangye import __version__
    from xiangye.core.dates import local_date_of
    from xiangye.data.crypto import FieldCipher
    from xiangye.data.db import open_database
    from xiangye.data.keyring import DpapiKeyProvider, KeyUnavailableError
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

    def fail(title: str, message: str) -> int:
        if args.selftest:
            try:
                log_path.write_text(
                    json.dumps({"ok": False, "error": message}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                pass
        else:
            QMessageBox.critical(None, title, message)
        return 2

    try:
        key = DpapiKeyProvider(data_dir).get_key()
    except KeyUnavailableError as exc:
        return fail(
            "无法打开数据",
            f"无法读取数据库密钥（{exc.code}）。\n"
            "为避免覆盖数据，程序不会重建空库。\n"
            f"数据目录：{data_dir}\n详情：{exc.detail}",
        )

    try:
        db = open_database(data_dir / "xiangye.db", FieldCipher(key))
    except Exception as exc:  # noqa: BLE001 - 打不开库要给出可读原因，而不是崩溃弹窗
        return fail(
            "无法打开数据",
            f"无法打开数据库。\n数据目录：{data_dir}\n详情：{exc}",
        )
    settings = load_settings(db)
    now = int(time.time() * 1000)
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

    window = MainWindow(db, settings, data_dir, __version__)
    window.show()

    if not args.selftest:
        from xiangye.data.keyring import default_data_dir

        if data_dir.resolve() != default_data_dir().resolve():
            window.status(f"当前账户不可写用户数据目录，数据保存在：{data_dir}")

    if args.selftest:
        run_selftest(app, window, log_path, data_dir / "shots")
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
