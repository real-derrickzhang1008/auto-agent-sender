from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap


def build_light_palette() -> QPalette:
    """Force a consistent light QPalette so Windows 11 Dark Mode never creates white-on-white popups."""
    palette = QPalette()

    bg_window = QColor("#F8FAFC")
    bg_base = QColor("#FFFFFF")
    bg_alt = QColor("#F8FAFC")
    bg_button = QColor("#FFFFFF")
    text_primary = QColor("#0F172A")
    text_disabled = QColor("#94A3B8")
    text_placeholder = QColor("#64748B")
    highlight = QColor("#2563EB")
    highlight_text = QColor("#FFFFFF")

    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.Window, bg_window)
        palette.setColor(group, QPalette.ColorRole.WindowText, text_primary)
        palette.setColor(group, QPalette.ColorRole.Base, bg_base)
        palette.setColor(group, QPalette.ColorRole.AlternateBase, bg_alt)
        palette.setColor(group, QPalette.ColorRole.ToolTipBase, QColor("#0F172A"))
        palette.setColor(group, QPalette.ColorRole.ToolTipText, QColor("#FFFFFF"))
        palette.setColor(group, QPalette.ColorRole.Text, text_primary)
        palette.setColor(group, QPalette.ColorRole.Button, bg_button)
        palette.setColor(group, QPalette.ColorRole.ButtonText, text_primary)
        palette.setColor(group, QPalette.ColorRole.BrightText, QColor("#DC2626"))
        palette.setColor(group, QPalette.ColorRole.Link, highlight)
        palette.setColor(group, QPalette.ColorRole.Highlight, highlight)
        palette.setColor(group, QPalette.ColorRole.HighlightedText, highlight_text)
        palette.setColor(group, QPalette.ColorRole.PlaceholderText, text_placeholder)

    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, bg_window)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, text_disabled)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, QColor("#F1F5F9"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, text_disabled)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor("#F1F5F9"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, text_disabled)
    return palette


APP_STYLESHEET = """
QWidget {
    color: #0F172A;
    font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog, QMessageBox {
    background-color: #F8FAFC;
    color: #0F172A;
}

QMessageBox QLabel, QLabel, QCheckBox, QRadioButton {
    color: #0F172A;
    background-color: transparent;
}

QWidget#HeaderBar {
    background-color: #FFFFFF;
    border-bottom: 1px solid #E2E8F0;
}

QLabel#AppTitle {
    font-size: 17px;
    font-weight: 700;
    color: #0F172A;
}

QLabel#AppSubtitle {
    font-size: 12px;
    color: #64748B;
}

QLabel#StatusBadgeRunning {
    background-color: #ECFDF5;
    color: #047857;
    border: 1px solid #A7F3D0;
    border-radius: 11px;
    padding: 3px 10px;
    font-weight: 600;
    font-size: 12px;
}

QLabel#StatusBadgePaused {
    background-color: #FEF3C7;
    color: #B45309;
    border: 1px solid #FDE68A;
    border-radius: 11px;
    padding: 3px 10px;
    font-weight: 600;
    font-size: 12px;
}

QTabWidget::pane {
    border: 1px solid #E2E8F0;
    background-color: #FFFFFF;
    border-radius: 8px;
    margin-top: -1px;
}

QTabBar::tab {
    background-color: #F1F5F9;
    color: #475569;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    border: 1px solid #E2E8F0;
    border-bottom: none;
    font-weight: 500;
}

QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #0F172A;
    font-weight: 600;
}

QPushButton {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 6px 13px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
}

QPushButton:pressed {
    background-color: #E2E8F0;
}

QPushButton:disabled {
    color: #94A3B8;
    background-color: #F8FAFC;
    border-color: #E2E8F0;
}

QPushButton#PrimaryButton {
    background-color: #2563EB;
    color: #FFFFFF;
    border: 1px solid #2563EB;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #1D4ED8;
    border-color: #1D4ED8;
}

QPushButton#DangerButton {
    color: #DC2626;
    border-color: #FECACA;
    background-color: #FEF2F2;
}

QPushButton#DangerButton:hover {
    background-color: #FEE2E2;
    border-color: #FCA5A5;
}

QTableWidget, QListWidget {
    background-color: #FFFFFF;
    alternate-background-color: #F8FAFC;
    color: #0F172A;
    border: 1px solid #E2E8F0;
    border-radius: 6px;
    gridline-color: #F1F5F9;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
}

QListWidget::item {
    color: #0F172A;
    padding: 6px 8px;
}

QListWidget::item:selected {
    background-color: #DBEAFE;
    color: #0F172A;
}

QHeaderView::section {
    background-color: #F8FAFC;
    color: #475569;
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid #E2E8F0;
    border-right: 1px solid #F1F5F9;
    font-weight: 600;
    font-size: 12px;
}

QLineEdit, QComboBox, QDateTimeEdit, QSpinBox, QPlainTextEdit, QTextEdit {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 6px 8px;
    selection-background-color: #2563EB;
    selection-color: #FFFFFF;
}

QLineEdit:focus, QComboBox:focus, QDateTimeEdit:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border-color: #2563EB;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    selection-background-color: #DBEAFE;
    selection-color: #0F172A;
    outline: none;
}

QComboBox QAbstractItemView::item {
    background-color: #FFFFFF;
    color: #0F172A;
    padding: 6px 10px;
    min-height: 22px;
}

QComboBox QAbstractItemView::item:hover,
QComboBox QAbstractItemView::item:selected {
    background-color: #DBEAFE;
    color: #0F172A;
}

QMenu {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    padding: 4px 0;
}

QMenu::item {
    color: #0F172A;
    padding: 6px 20px;
}

QMenu::item:selected {
    background-color: #DBEAFE;
    color: #0F172A;
}

QCalendarWidget QWidget {
    background-color: #FFFFFF;
    color: #0F172A;
}

QCalendarWidget QToolButton {
    color: #0F172A;
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 4px;
    padding: 4px 8px;
}

QCalendarWidget QAbstractItemView:enabled {
    background-color: #FFFFFF;
    color: #0F172A;
    selection-background-color: #2563EB;
    selection-color: #FFFFFF;
}

QToolTip {
    background-color: #0F172A;
    color: #FFFFFF;
    border: 1px solid #334155;
    padding: 4px 8px;
}

QGroupBox {
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: 600;
    color: #334155;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
"""


def build_app_icon() -> QIcon:
    """Create a crisp vector-rendered icon without requiring external image files."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Rounded square badge
    painter.setBrush(QColor("#2563EB"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)

    # Clock ring
    pen = QPen(QColor("#FFFFFF"), 4.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(16, 16, 32, 32)

    # Clock hands
    painter.drawLine(32, 32, 32, 22)
    painter.drawLine(32, 32, 40, 36)

    painter.end()
    return QIcon(pixmap)
