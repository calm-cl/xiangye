"""视觉令牌与全局样式（§5：低饱和、单一强调色、大留白、轻磨砂）。"""

from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QApplication

COLORS = {
    "bg": "#F6F5F2",
    "surface": "#FFFFFF",
    "wash": "#F0EFEA",
    "wash_strong": "#E9E7E0",
    "line": "#E6E4DD",
    "ink": "#24251F",
    "ink_secondary": "#5C5F57",
    "ink_tertiary": "#8E9188",
    "accent": "#5A7568",
    "accent_hover": "#4E6659",
    "accent_soft": "#E7EEE9",
    "warm": "#A4743F",
    "warm_soft": "#F3EADF",
    "danger": "#9A5B57",
}

FONT_FAMILY = "Microsoft YaHei UI"

QSS = f"""
* {{
    font-family: "{FONT_FAMILY}";
    color: {COLORS['ink']};
}}
QMainWindow, QWidget#root {{
    background: {COLORS['bg']};
}}
QWidget#sidebar {{
    background: {COLORS['surface']};
    border-right: 1px solid {COLORS['line']};
}}
QLabel#h1 {{ font-size: 26px; font-weight: 300; letter-spacing: 1px; }}
QLabel#h2 {{ font-size: 17px; font-weight: 600; }}
QLabel#h3 {{ font-size: 14px; font-weight: 600; }}
QLabel#muted {{ color: {COLORS['ink_secondary']}; font-size: 12px; }}
QLabel#tiny {{ color: {COLORS['ink_tertiary']}; font-size: 11px; }}
QLabel#statValue {{ font-size: 30px; font-weight: 300; }}
QLabel#timer {{ font-size: 64px; font-weight: 200; letter-spacing: 2px; }}
QLabel#timerSmall {{ font-size: 40px; font-weight: 200; }}
QFrame#card {{
    background: {COLORS['surface']};
    border: 1px solid {COLORS['line']};
    border-radius: 12px;
}}
QFrame#cardSoft {{
    background: {COLORS['wash']};
    border: 1px solid {COLORS['line']};
    border-radius: 12px;
}}
QFrame#cardAccent {{
    background: {COLORS['accent_soft']};
    border: 1px solid #D5E1D9;
    border-radius: 12px;
}}
QPushButton#primary {{
    background: {COLORS['accent']};
    color: #FFFFFF;
    border: none;
    border-radius: 9px;
    padding: 10px 20px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#primary:hover {{ background: {COLORS['accent_hover']}; }}
QPushButton#primary:pressed {{ background: #43594D; padding-top: 11px; }}
QPushButton#primary:disabled {{ background: #B9C6BE; }}
QPushButton#primaryHero {{
    background: {COLORS['accent']};
    color: #FFFFFF;
    border: none;
    border-radius: 12px;
    padding: 15px 30px;
    font-size: 15px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QPushButton#primaryHero:hover {{ background: {COLORS['accent_hover']}; }}
QPushButton#primaryHero:pressed {{ background: #43594D; padding-top: 16px; }}
QPushButton#primaryHero:disabled {{ background: #B9C6BE; color: #F4F6F4; }}
QPushButton#ghost {{
    background: transparent;
    color: {COLORS['ink_secondary']};
    border: 1px solid {COLORS['line']};
    border-radius: 9px;
    padding: 9px 16px;
    font-size: 12px;
}}
QPushButton#ghost:hover {{ background: {COLORS['wash']}; color: {COLORS['ink']}; }}
QPushButton#ghost:disabled {{ color: #B5B7B0; border-color: #EDEBE5; }}
QPushButton#chip {{
    background: {COLORS['wash']};
    color: {COLORS['ink_secondary']};
    border: 1px solid {COLORS['line']};
    border-radius: 14px;
    padding: 6px 14px;
    font-size: 12px;
}}
QPushButton#chip:checked {{
    background: {COLORS['accent_soft']};
    border-color: {COLORS['accent']};
    color: {COLORS['accent']};
}}
QPushButton#nav {{
    background: transparent;
    border: none;
    border-radius: 9px;
    padding: 10px 14px;
    text-align: left;
    font-size: 13px;
    color: {COLORS['ink_secondary']};
}}
QPushButton#nav:hover {{ background: {COLORS['wash']}; color: {COLORS['ink']}; }}
QPushButton#nav:checked {{
    background: {COLORS['accent_soft']};
    color: {COLORS['accent']};
    font-weight: 600;
}}
QPushButton#danger {{
    background: transparent;
    color: {COLORS['danger']};
    border: 1px solid #E3D2D0;
    border-radius: 9px;
    padding: 9px 16px;
    font-size: 12px;
}}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateTimeEdit {{
    background: {COLORS['surface']};
    border: 1px solid {COLORS['line']};
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 13px;
    selection-background-color: {COLORS['accent_soft']};
    selection-color: {COLORS['ink']};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QDateTimeEdit:focus {{
    border-color: {COLORS['accent']};
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {COLORS['surface']};
    border: 1px solid {COLORS['line']};
    selection-background-color: {COLORS['accent_soft']};
    selection-color: {COLORS['ink']};
    outline: none;
}}
QTableWidget {{
    background: {COLORS['surface']};
    border: 1px solid {COLORS['line']};
    border-radius: 12px;
    gridline-color: transparent;
    font-size: 12px;
    selection-background-color: {COLORS['accent_soft']};
    selection-color: {COLORS['ink']};
}}
QTableWidget::item {{ padding: 8px; border-bottom: 1px solid {COLORS['wash']}; }}
QHeaderView::section {{
    background: {COLORS['surface']};
    color: {COLORS['ink_tertiary']};
    border: none;
    border-bottom: 1px solid {COLORS['line']};
    padding: 8px;
    font-size: 11px;
}}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #D9D7D0; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QProgressBar {{
    background: {COLORS['wash_strong']};
    border: none;
    border-radius: 6px;
    min-height: 16px;
    max-height: 16px;
    text-align: center;
    font-size: 10px;
    color: {COLORS['ink_secondary']};
}}
QProgressBar::chunk {{ background: {COLORS['accent']}; border-radius: 6px; }}
QCheckBox {{ font-size: 13px; spacing: 8px; color: {COLORS['ink_secondary']}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #CFCDC5; background: #FFFFFF; }}
QCheckBox::indicator:checked {{ background: {COLORS['accent']}; border-color: {COLORS['accent']}; }}
QStatusBar {{ background: {COLORS['surface']}; border-top: 1px solid {COLORS['line']}; }}
QStatusBar QLabel {{ color: {COLORS['ink_secondary']}; font-size: 11px; }}
QDialog {{ background: {COLORS['bg']}; }}
QMenu {{ background: {COLORS['surface']}; border: 1px solid {COLORS['line']}; padding: 6px; }}
QMenu::item {{ padding: 7px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {COLORS['accent_soft']}; }}
QToolTip {{
    background: {COLORS['ink']};
    color: #FFFFFF;
    border: none;
    padding: 6px 8px;
    font-size: 11px;
}}
"""


def apply_theme(app: QApplication) -> None:
    font = QFont(FONT_FAMILY, 10)
    font.setStyleHint(QFont.SansSerif)
    app.setFont(font)
    app.setStyleSheet(QSS)
