"""快捷键注册表：F1 清单、按钮 tooltip 与冲突检查的唯一来源。

原则：
- 全局快捷键不与 Ctrl+1..7 / Ctrl+N / Ctrl+E / Ctrl+L / F5 冲突。
- 对话框内的 Enter / Ctrl+Enter 只作用于当前窗口，允许在不同对话框重复。
- 中文输入法组词时，裸 Enter 由 ImeEnterGuard 吞掉，Ctrl+Enter 始终可提交。
"""

from dataclasses import dataclass
from typing import Iterable, List, Tuple

from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .theme import COLORS
from .widgets import GhostButton, H2, Muted, Row


@dataclass(frozen=True)
class Shortcut:
    keys: str
    action: str
    scope: str
    group: str
    legacy: bool = False


SHORTCUTS: Tuple[Shortcut, ...] = (
    Shortcut("Ctrl+1..7", "切换七个页面", "主窗口", "全局", True),
    Shortcut("Ctrl+N", "记一笔", "主窗口", "全局", True),
    Shortcut("Ctrl+E", "导出数据", "主窗口", "全局", True),
    Shortcut("Ctrl+L", "立即锁定", "主窗口", "全局", True),
    Shortcut("F5", "刷新全部页面", "主窗口", "全局", True),
    Shortcut("F1", "查看快捷键清单", "主窗口", "全局"),
    Shortcut("Ctrl+R", "刷新灵感卡（本地缓存）", "今日", "灵感"),
    Shortcut("Ctrl+Shift+V", "手动粘贴热点", "今日", "灵感"),
    Shortcut("Alt+S", "存为灵感", "今日 · 灵感卡", "灵感"),
    Shortcut("Alt+T", "今天做一件", "今日 · 灵感卡", "灵感"),
    Shortcut("Alt+O", "打开链接", "今日 · 灵感卡", "灵感"),
    Shortcut("Enter", "提交（输入法组词时不触发）", "对话框", "对话框"),
    Shortcut("Ctrl+Enter", "提交（输入法组词时也可用）", "对话框", "对话框"),
    Shortcut("Esc", "关闭 / 收起", "对话框", "对话框"),
)

# 旧版已存在、必须保留的全局快捷键。
LEGACY_GLOBAL = (
    "Ctrl+1", "Ctrl+2", "Ctrl+3", "Ctrl+4", "Ctrl+5", "Ctrl+6", "Ctrl+7",
    "Ctrl+N", "Ctrl+E", "Ctrl+L", "F5",
)

GROUPS = ("全局", "灵感", "对话框")


def expand_keys(keys: str) -> List[str]:
    """把 Ctrl+1..7 展开成具体键位，用于冲突检查。"""
    if ".." not in keys:
        return [keys]
    prefix, _, rest = keys.partition("..")
    head, _, start = prefix.rpartition("+")
    if not head or not start.isdigit() or not rest.isdigit():
        return [keys]
    low, high = int(start), int(rest)
    return [f"{head}+{index}" for index in range(low, high + 1)]


def tooltip(text: str, keys: str = "") -> str:
    return f"{text}（{keys}）" if keys else text


def assert_no_conflicts(shortcuts: Iterable[Shortcut] = SHORTCUTS) -> None:
    """窗口级快捷键不得重复；对话框内的 Enter/Ctrl+Enter 不参与检查。"""
    seen: dict = {}
    for item in shortcuts:
        if item.scope == "对话框":
            continue
        for key in expand_keys(item.keys):
            if key in seen:
                raise ValueError(
                    f"快捷键冲突：{key} 同时用于「{seen[key]}」与「{item.action}」"
                )
            seen[key] = item.action
    missing = [key for key in LEGACY_GLOBAL if key not in seen]
    if missing:
        raise ValueError(f"旧版快捷键被移除：{', '.join(missing)}")


def grouped(shortcuts: Iterable[Shortcut] = SHORTCUTS) -> List[Tuple[str, List[Shortcut]]]:
    result = []
    for group in GROUPS:
        rows = [item for item in shortcuts if item.group == group]
        if rows:
            result.append((group, rows))
    return result


class ShortcutHelpDialog(QDialog):
    """F1：由注册表生成，避免文档与实现不一致。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("快捷键")
        self.resize(620, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        layout.addWidget(H2("快捷键"))
        layout.addWidget(Muted("与现有页面导航、记账、导出、锁定、刷新互不冲突。"))

        rows = [(group, item) for group, items in grouped() for item in items]
        table = QTableWidget(len(rows), 3)
        table.setHorizontalHeaderLabels(["快捷键", "作用", "范围"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        for row, (_group, item) in enumerate(rows):
            table.setItem(row, 0, QTableWidgetItem(item.keys))
            table.setItem(row, 1, QTableWidgetItem(item.action))
            table.setItem(row, 2, QTableWidgetItem(item.scope))
        layout.addWidget(table)

        actions = Row()
        actions.add(1)
        close = GhostButton("关闭")
        close.clicked.connect(self.accept)
        actions.add(close)
        layout.addWidget(actions)
        self.table = table
        self.setStyleSheet(f"QDialog {{ background: {COLORS['bg']}; }}")
