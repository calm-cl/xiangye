"""输入法友好的提交守卫。

中文输入法组词时，Enter 是「上屏候选词」，不是提交。Qt 的 QLineEdit.returnPressed
通常已经避开了组词阶段，但不同平台/输入法仍有差异，因此这里显式跟踪
QEvent.InputMethod 的 preeditString，并在组词期间吞掉无修饰 Enter。
Ctrl+Enter 不经过该守卫，永远可提交。
"""

from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import QPlainTextEdit, QShortcut


class ImeEnterGuard(QObject):
    def __init__(self, widget, parent=None):
        super().__init__(parent or widget)
        self.widget = widget
        self.composing = False
        widget.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt 命名
        if obj is self.widget:
            if event.type() == QEvent.InputMethod:
                self.composing = bool(event.preeditString())
            elif event.type() == QEvent.KeyPress:
                key = event.key()
                plain = not (
                    event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier)
                )
                if key in (Qt.Key_Return, Qt.Key_Enter) and plain and self.composing:
                    return True
        return False


def install_ctrl_enter(dialog, submit) -> QShortcut:
    """对话框内 Ctrl+Enter 保底提交。"""
    shortcut = QShortcut(QKeySequence("Ctrl+Return"), dialog)
    shortcut.setContext(Qt.WidgetWithChildrenShortcut)
    shortcut.activated.connect(submit)
    return shortcut


def install_line_submit(dialog, line_edit, button, submit) -> ImeEnterGuard:
    """单行输入：Enter 提交、Ctrl+Enter 保底、空值禁用。"""
    line_edit.returnPressed.connect(submit)
    line_edit.textChanged.connect(lambda text: button.setEnabled(bool(text.strip())))
    button.setEnabled(bool(line_edit.text().strip()))
    install_ctrl_enter(dialog, submit)
    return ImeEnterGuard(line_edit)


def install_multiline_submit(dialog, text_edit, button, submit) -> QShortcut:
    """多行输入：普通 Enter 只换行，只有 Ctrl+Enter 提交。"""
    text_edit.textChanged.connect(
        lambda: button.setEnabled(bool(text_edit.toPlainText().strip()))
    )
    button.setEnabled(bool(text_edit.toPlainText().strip()))
    return install_ctrl_enter(dialog, submit)
