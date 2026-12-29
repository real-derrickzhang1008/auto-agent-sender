from __future__ import annotations

from pathlib import Path
import tempfile

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap, QPolygonF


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


def _save_checkmark_png(path: Path) -> None:
    size = 32
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("#FFFFFF"), 4.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(7.0, 16.5), QPointF(13.5, 23.0))
    p.drawLine(QPointF(13.5, 23.0), QPointF(25.5, 9.5))
    p.end()
    pm.save(str(path), "PNG")


def _save_radio_dot_png(path: Path) -> None:
    size = 32
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FFFFFF"))
    p.drawEllipse(QPointF(16.0, 16.0), 6.5, 6.5)
    p.end()
    pm.save(str(path), "PNG")


def _save_arrow_png(path: Path, direction: str, color_hex: str) -> None:
    size = 24
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color_hex))
    if direction == "up":
        poly = QPolygonF([QPointF(12.0, 6.0), QPointF(20.0, 17.0), QPointF(4.0, 17.0)])
    else:
        poly = QPolygonF([QPointF(4.0, 7.0), QPointF(20.0, 7.0), QPointF(12.0, 18.0)])
    p.drawPolygon(poly)
    p.end()
    pm.save(str(path), "PNG")


def _ensure_ui_icon_urls() -> dict[str, str]:
    """Render crisp HiDPI control indicator icons into a local temp folder for QSS url()."""
    icon_dir = Path(tempfile.gettempdir()) / "auto_agent_sender_ui_v2"
    icon_dir.mkdir(parents=True, exist_ok=True)

    check_path = icon_dir / "check_white.png"
    radio_path = icon_dir / "radio_dot.png"
    up_path = icon_dir / "arrow_up.png"
    down_path = icon_dir / "arrow_down.png"
    up_dis_path = icon_dir / "arrow_up_disabled.png"
    down_dis_path = icon_dir / "arrow_down_disabled.png"

    _save_checkmark_png(check_path)
    _save_radio_dot_png(radio_path)
    _save_arrow_png(up_path, "up", "#334155")
    _save_arrow_png(down_path, "down", "#334155")
    _save_arrow_png(up_dis_path, "up", "#94A3B8")
    _save_arrow_png(down_dis_path, "down", "#94A3B8")

    return {
        "check_white": check_path.as_posix(),
        "radio_dot": radio_path.as_posix(),
        "arrow_up": up_path.as_posix(),
        "arrow_down": down_path.as_posix(),
        "arrow_up_disabled": up_dis_path.as_posix(),
        "arrow_down_disabled": down_dis_path.as_posix(),
    }


_BASE_STYLESHEET_TEMPLATE = """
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

QFrame#OptionCard {
    background-color: #FFFFFF;
    border: 1.5px solid #CBD5E1;
    border-radius: 8px;
}

QFrame#OptionCardActive {
    background-color: #EFF6FF;
    border: 1.5px solid #3B82F6;
    border-radius: 8px;
}

QFrame#ShutdownCard {
    background-color: #FFFFFF;
    border: 1.5px solid #CBD5E1;
    border-radius: 8px;
}

QFrame#ShutdownCardActive {
    background-color: #FFFBEB;
    border: 1.5px solid #F59E0B;
    border-radius: 8px;
}

QWidget#BrowserTabStrip {
    background-color: #E2E8F0;
    border-bottom: 1px solid #CBD5E1;
}

QPushButton#BrowserTabUIInactive, QPushButton#BrowserTabCLIInactive {
    background-color: #E2E8F0;
    color: #475569;
    border: 1px solid transparent;
    border-bottom: none;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    padding: 9px 20px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#BrowserTabUIInactive:hover, QPushButton#BrowserTabCLIInactive:hover {
    background-color: #F1F5F9;
    color: #0F172A;
}

QPushButton#BrowserTabUIActive {
    background-color: #FFFFFF;
    color: #1D4ED8;
    border: 1px solid #CBD5E1;
    border-top: 3px solid #2563EB;
    border-bottom: 1px solid #FFFFFF;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    padding: 9px 20px;
    font-size: 13px;
    font-weight: 700;
}

QPushButton#BrowserTabCLIActive {
    background-color: #FFFFFF;
    color: #047857;
    border: 1px solid #CBD5E1;
    border-top: 3px solid #059669;
    border-bottom: 1px solid #FFFFFF;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    padding: 9px 20px;
    font-size: 13px;
    font-weight: 700;
}

QFrame#BrowserPageHost {
    background-color: #FFFFFF;
}

QFrame#DialogFooter {
    background-color: #F8FAFC;
    border-top: 1px solid #E2E8F0;
}

QFrame#ModeBannerUI {
    background-color: #EFF6FF;
    border: 1px solid #BFDBFE;
    border-left: 4px solid #2563EB;
    border-radius: 6px;
}

QFrame#ModeBannerCLI {
    background-color: #ECFDF5;
    border: 1px solid #A7F3D0;
    border-left: 4px solid #059669;
    border-radius: 6px;
}

QPushButton#CLIPrimaryButton {
    background-color: #059669;
    color: #FFFFFF;
    border: 1px solid #059669;
    font-weight: 600;
}

QPushButton#CLIPrimaryButton:hover {
    background-color: #047857;
    border-color: #047857;
}

QLabel#CLIStatusReady {
    background-color: #ECFDF5;
    color: #047857;
    border: 1px solid #A7F3D0;
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 12px;
    font-weight: 600;
}

QLabel#CLIStatusMissing {
    background-color: #FEF2F2;
    color: #DC2626;
    border: 1px solid #FECACA;
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 12px;
    font-weight: 600;
}

QCheckBox {
    spacing: 9px;
    font-weight: 600;
    color: #0F172A;
}

QCheckBox::indicator {
    width: 19px;
    height: 19px;
    border-radius: 5px;
    border: 2px solid #475569;
    background-color: #FFFFFF;
}

QCheckBox::indicator:hover {
    border-color: #2563EB;
    background-color: #EFF6FF;
}

QCheckBox::indicator:checked {
    border-color: #2563EB;
    background-color: #2563EB;
    image: url(__CHECK_WHITE__);
}

QCheckBox#ShutdownCheckBox::indicator:hover {
    border-color: #D97706;
    background-color: #FEF3C7;
}

QCheckBox#ShutdownCheckBox::indicator:checked {
    border-color: #D97706;
    background-color: #D97706;
    image: url(__CHECK_WHITE__);
}

QRadioButton {
    spacing: 8px;
    font-weight: 500;
    color: #0F172A;
}

QRadioButton::indicator {
    width: 18px;
    height: 18px;
    border-radius: 10px;
    border: 2px solid #475569;
    background-color: #FFFFFF;
}

QRadioButton::indicator:hover {
    border-color: #2563EB;
    background-color: #EFF6FF;
}

QRadioButton::indicator:checked {
    border-color: #2563EB;
    background-color: #2563EB;
    image: url(__RADIO_DOT__);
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

QSpinBox {
    padding-right: 26px;
}

QSpinBox:disabled {
    background-color: #F1F5F9;
    color: #94A3B8;
    border-color: #E2E8F0;
}

QSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid #CBD5E1;
    border-bottom: 1px solid #CBD5E1;
    border-top-right-radius: 6px;
    background-color: #F8FAFC;
}

QSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 24px;
    border-left: 1px solid #CBD5E1;
    border-bottom-right-radius: 6px;
    background-color: #F8FAFC;
}

QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background-color: #E2E8F0;
}

QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {
    background-color: #CBD5E1;
}

QSpinBox::up-button:disabled, QSpinBox::down-button:disabled {
    background-color: #F1F5F9;
    border-color: #E2E8F0;
}

QSpinBox::up-arrow {
    image: url(__ARROW_UP__);
    width: 10px;
    height: 10px;
}

QSpinBox::down-arrow {
    image: url(__ARROW_DOWN__);
    width: 10px;
    height: 10px;
}

QSpinBox::up-arrow:disabled {
    image: url(__ARROW_UP_DISABLED__);
    width: 10px;
    height: 10px;
}

QSpinBox::down-arrow:disabled {
    image: url(__ARROW_DOWN_DISABLED__);
    width: 10px;
    height: 10px;
}

QComboBox::drop-down, QDateTimeEdit::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid #E2E8F0;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
    background-color: #F8FAFC;
}

QComboBox::down-arrow, QDateTimeEdit::down-arrow {
    image: url(__ARROW_DOWN__);
    width: 10px;
    height: 10px;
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


def _apply_icon_urls(template: str, urls: dict[str, str]) -> str:
    return (
        template.replace("__CHECK_WHITE__", urls.get("check_white", ""))
        .replace("__RADIO_DOT__", urls.get("radio_dot", ""))
        .replace("__ARROW_UP__", urls.get("arrow_up", ""))
        .replace("__ARROW_DOWN__", urls.get("arrow_down", ""))
        .replace("__ARROW_UP_DISABLED__", urls.get("arrow_up_disabled", ""))
        .replace("__ARROW_DOWN_DISABLED__", urls.get("arrow_down_disabled", ""))
    )


def get_app_stylesheet() -> str:
    """Build stylesheet with runtime-rendered vector icons for checkboxes, radios, and spinboxes."""
    return _apply_icon_urls(_BASE_STYLESHEET_TEMPLATE, _ensure_ui_icon_urls())


# Backwards-compatible fallback constant for tests importing APP_STYLESHEET directly
APP_STYLESHEET = _apply_icon_urls(_BASE_STYLESHEET_TEMPLATE, {})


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
