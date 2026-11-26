"""通用控件：卡片、按钮、统计块、进度条、周柱状图、滚动页。"""

from typing import List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QPainter, QPen
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .theme import COLORS


class H1(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("h1")


class H2(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("h2")


class H3(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("h3")


class Muted(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("muted")
        self.setWordWrap(True)


class Tiny(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("tiny")


class Card(QFrame):
    def __init__(self, parent=None, variant: str = "card"):
        super().__init__(parent)
        self.setObjectName(variant)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 18, 20, 18)
        self.body.setSpacing(10)


class Row(QWidget):
    def __init__(self, parent=None, spacing: int = 8):
        super().__init__(parent)
        self.layout_ = QHBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(spacing)

    def add(self, widget, stretch: int = 0):
        if isinstance(widget, int):
            self.layout_.addStretch(widget)
        else:
            self.layout_.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout):
        self.layout_.addLayout(layout)


class PrimaryButton(QPushButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("primary")
        self.setCursor(Qt.PointingHandCursor)


class GhostButton(QPushButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("ghost")
        self.setCursor(Qt.PointingHandCursor)


class DangerButton(QPushButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("danger")
        self.setCursor(Qt.PointingHandCursor)


class Chip(QPushButton):
    def __init__(self, text: str, checked: bool = False, parent=None):
        super().__init__(text, parent)
        self.setObjectName("chip")
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)


class Stat(Card):
    def __init__(self, label: str, value: str = "—", hint: str = "", parent=None):
        super().__init__(parent)
        self.label = Muted(label)
        self.value = QLabel(value)
        self.value.setObjectName("statValue")
        self.hint = Tiny(hint)
        self.body.addWidget(self.label)
        self.body.addWidget(self.value)
        self.body.addWidget(self.hint)
        self.body.setSpacing(4)

    def set_value(self, value: str, hint: Optional[str] = None) -> None:
        self.value.setText(value)
        if hint is not None:
            self.hint.setText(hint)


class Progress(QWidget):
    """细进度条：0–1，超出时变暖色。"""

    def __init__(self, parent=None, height: int = 6):
        super().__init__(parent)
        self.ratio = 0.0
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_ratio(self, ratio: float) -> None:
        self.ratio = max(0.0, min(1.4, float(ratio)))
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        radius = self.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(COLORS["wash_strong"]))
        painter.drawRoundedRect(self.rect(), radius, radius)
        width = int(self.width() * min(1.0, self.ratio))
        if width > 0:
            color = COLORS["warm"] if self.ratio > 1 else COLORS["accent"]
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(0, 0, max(width, int(self.height())), self.height(), radius, radius)


class BarChart(QWidget):
    """周专注柱状图：只在周报出现（§5 图表纪律）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values: List[int] = [0] * 7
        self.labels = ["一", "二", "三", "四", "五", "六", "日"]
        self.setMinimumHeight(170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_values(self, values: List[int]) -> None:
        self.values = list(values) + [0] * (7 - len(values))
        self.update()

    def paintEvent(self, _event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width = self.width()
        height = self.height()
        base_y = height - 26
        top_pad = 18
        slot = width / 7
        peak = max(self.values) if any(self.values) else 1
        painter.setPen(QPen(QColor(COLORS["line"]), 1))
        painter.drawLine(0, base_y, width, base_y)

        for index, value in enumerate(self.values):
            bar_w = max(10, int(slot * 0.34))
            x = int(slot * index + (slot - bar_w) / 2)
            usable = base_y - top_pad
            bar_h = int(usable * (value / peak)) if peak else 0
            if bar_h > 0:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(COLORS["accent"]))
                painter.drawRoundedRect(x, base_y - bar_h, bar_w, bar_h, 5, 5)
            painter.setPen(QColor(COLORS["ink_tertiary"]))
            font = QFont(self.font())
            font.setPointSize(9)
            painter.setFont(font)
            painter.drawText(
                int(slot * index), base_y + 6, int(slot), 18, Qt.AlignHCenter, self.labels[index]
            )
            if value > 0:
                painter.setPen(QColor(COLORS["ink_secondary"]))
                painter.drawText(
                    int(slot * index),
                    max(0, base_y - bar_h - 18),
                    int(slot),
                    16,
                    Qt.AlignHCenter,
                    f"{value // 60_000}m",
                )


class ScrollPage(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        container = QWidget()
        container.setObjectName("root")
        self.setWidget(container)
        self.content = QVBoxLayout(container)
        self.content.setContentsMargins(34, 26, 34, 30)
        self.content.setSpacing(16)

    def add(self, widget, stretch: int = 0):
        self.content.addWidget(widget, stretch)
        return widget

    def add_stretch(self) -> None:
        self.content.addStretch(1)


class Page(ScrollPage):
    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        header = QVBoxLayout()
        header.setSpacing(4)
        header.addWidget(H1(title))
        if subtitle:
            header.addWidget(Muted(subtitle))
        self.content.addLayout(header)

    def reload(self) -> None:  # 子类覆写
        pass


def divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setStyleSheet(f"color: {COLORS['line']}; background: {COLORS['line']}; max-height: 1px;")
    return line


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        else:
            child = item.layout()
            if child is not None:
                clear_layout(child)
