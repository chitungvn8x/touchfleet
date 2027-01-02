# src/ui/theme.py
"""Shared colours, icons and stylesheet."""
from PySide6 import QtCore, QtGui, QtWidgets

BG = "#14161a"
SURFACE = "#1d2026"
SURFACE_HI = "#292d35"
BORDER = "#343944"
TEXT = "#e6e8ec"
MUTED = "#8b92a0"
ACCENT = "#4c8dff"
GREEN = "#35c28a"
AMBER = "#e5a93b"
RED = "#ef5b5b"

# Glyphs from "Segoe MDL2 Assets", which ships with Windows 10 and 11
ICONS = {
    "refresh": "\ue72c", "play": "\ue768", "stop": "\ue71a", "sync": "\ue895",
    "lock": "\ue72e", "unlock": "\ue785", "zoom_in": "\ue8a3", "zoom_out": "\ue71f",
    "enlarge": "\ue740", "shrink": "\ue73f",
    "restart": "\ue777", "settings": "\ue713", "apk": "\ue896", "recent": "\ue81c",
    "import": "\ue8b5", "export": "\uede1", "folder": "\ue8b7", "file": "\ue8a5",
    "tasks": "\ue7c4", "home": "\ue80f", "close": "\ue711",
    "edit": "\ue70f", "hide": "\ued1a", "eye": "\ue7b3",
    "usb": "\ue88e", "wifi": "\ue701", "emulator": "\ue7f4",
}
CONNECTION_LABELS = {"usb": "USB", "wifi": "Wi-Fi", "emulator": "Giả lập"}


def pixmap(name: str, color: str = TEXT, size: int = 16) -> QtGui.QPixmap:
    ratio = 2
    pm = QtGui.QPixmap(size * ratio, size * ratio)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.TextAntialiasing)
    font = QtGui.QFont("Segoe MDL2 Assets")
    font.setPixelSize(int(size * ratio * 0.88))
    p.setFont(font)
    p.setPen(QtGui.QColor(color))
    p.drawText(pm.rect(), QtCore.Qt.AlignCenter, ICONS[name])
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def icon(name: str, color: str = TEXT, disabled: str = "#555b67") -> QtGui.QIcon:
    ic = QtGui.QIcon(pixmap(name, color))
    ic.addPixmap(pixmap(name, disabled), QtGui.QIcon.Disabled)
    return ic


def set_prop(widget: QtWidgets.QWidget, name: str, value):
    """Sets a dynamic property used by the stylesheet and re-applies the style."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class ElidedLabel(QtWidgets.QLabel):
    """Single-line label that shortens its text with '…' instead of forcing its parent wider."""

    def minimumSizeHint(self):
        return QtCore.QSize(0, super().minimumSizeHint().height())

    def sizeHint(self):
        return QtCore.QSize(self.fontMetrics().horizontalAdvance(self.text()) + 4, super().sizeHint().height())

    def paintEvent(self, event):
        p = QtWidgets.QStylePainter(self)
        opt = QtWidgets.QStyleOption()
        opt.initFrom(self)
        p.drawPrimitive(QtWidgets.QStyle.PE_Widget, opt)
        r = self.contentsRect()
        p.setPen(self.palette().color(QtGui.QPalette.WindowText))
        p.drawText(r, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft,
                   self.fontMetrics().elidedText(self.text(), QtCore.Qt.ElideRight, r.width()))


STYLESHEET = f"""
QMainWindow, QWidget#central, QWidget#header, QWidget#phoneArea {{ background: {BG}; }}
QWidget {{ font-family: "Segoe UI"; font-size: 12px; color: {TEXT}; }}
QToolTip {{ background: {SURFACE_HI}; color: {TEXT}; border: 1px solid {BORDER}; padding: 3px; }}

QPushButton, QToolButton {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px; padding: 0 8px;
}}
QPushButton:hover, QToolButton:hover {{ background: {SURFACE_HI}; border-color: #4a5160; }}
QPushButton:pressed, QToolButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: #555b67; background: transparent; border-color: #262a32; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

QPushButton[kind="chip"] {{ color: {MUTED}; }}
QPushButton[kind="chip"]:checked {{ color: {TEXT}; background: #22324d; border-color: {ACCENT}; }}
QPushButton[kind="chip"]:disabled {{ color: #555b67; background: transparent; border-color: #262a32; }}

QPushButton[sync="off"] {{ color: {TEXT}; }}
QPushButton[sync="ready"] {{ color: {AMBER}; border-color: {AMBER}; }}
QPushButton[sync="active"] {{ color: #ffffff; background: #1c7a55; border-color: {GREEN}; }}
QPushButton[sync="error"] {{ color: {RED}; border-color: {RED}; }}

QComboBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px; padding: 0 8px; }}
QComboBox:hover {{ background: {SURFACE_HI}; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color: #22324d; }}
QMenu {{ menu-scrollable: 1; background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: {SURFACE_HI}; }}
QMenu::item:disabled {{ color: #555b67; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px; }}

QLabel#info {{ color: {MUTED}; font-size: 11px; }}
QLabel#guide {{ color: {AMBER}; font-size: 11px; }}
QLabel#empty {{ color: {MUTED}; font-size: 13px; }}

DeviceCard {{ background: {SURFACE}; border: 2px solid {BORDER}; border-radius: 8px; }}
DeviceCard[role="master"] {{ border-color: {ACCENT}; }}
DeviceCard[role="slave"] {{ border-color: {AMBER}; }}
DeviceCard[viewonly="true"] {{ border-color: {RED}; }}
DeviceCard[drag="source"] {{ border: 2px dashed {MUTED}; }}
DeviceCard[drag="target"] {{ border-color: {GREEN}; background: #1d3a2a; }}
DeviceCard QLabel {{ background: transparent; border: none; }}
DeviceCard QLabel#title {{ font-weight: 600; }}
DeviceCard QLabel#status {{ font-size: 13px; }}
DeviceCard QPushButton {{ font-size: 11px; padding: 0 2px; border-radius: 5px; background: {SURFACE_HI}; }}
DeviceCard QPushButton:hover {{ background: {BORDER}; }}
DeviceCard QPushButton[kind="icon"] {{ background: transparent; border-color: transparent; }}
DeviceCard QPushButton[kind="icon"]:hover {{ background: {SURFACE_HI}; border-color: {BORDER}; }}
DeviceCard QPushButton[active="master"] {{ background: #2458b8; border-color: {ACCENT}; color: #ffffff; font-weight: 600; }}
DeviceCard QPushButton[active="slave"] {{ background: #7a5510; border-color: {AMBER}; color: #ffffff; font-weight: 600; }}
DeviceCard QPushButton[segment="left"] {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
DeviceCard QPushButton[segment="right"] {{ border-top-left-radius: 0; border-bottom-left-radius: 0; }}
DeviceCard QPushButton[active="zoom"] {{ background: #22324d; border-color: {ACCENT}; }}
DeviceCard QPushButton[active="viewonly"] {{ background: #5c2626; border-color: {RED}; }}
DeviceCard QPushButton:disabled {{ background: transparent; border-color: transparent; color: #555b67; }}

QFrame#taskPanel {{ background: {SURFACE}; border: 1px solid {ACCENT}; border-radius: 8px; }}
QFrame#taskPanel QScrollArea, QWidget#taskRows {{ background: transparent; border: none; }}
QPushButton#taskName {{ text-align: left; }}
QPushButton#taskClose:hover {{ background: #7a2a2a; border-color: {RED}; }}
QLabel#toast {{ background: {SURFACE_HI}; border: 1px solid {ACCENT}; border-radius: 6px; padding: 5px 8px; }}
QListWidget {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; }}
QListWidget::item {{ padding: 4px; }}
QListWidget::item:selected {{ background: #22324d; color: {TEXT}; }}
QMessageBox QPushButton {{ min-height: 26px; min-width: 72px; }}

QInputDialog, QDialog {{ background: {SURFACE}; }}
QLineEdit {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QInputDialog QPushButton {{ min-height: 26px; min-width: 64px; }}
"""
