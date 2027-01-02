# src/ui/device_card.py
import ctypes
from ctypes import wintypes
from PySide6 import QtCore, QtGui, QtWidgets
from src.core.device_manager import AndroidDevice
from src.ui import theme
from src.ui.phone_layout import CARD_CHROME_H, CARD_CHROME_W

user32 = ctypes.windll.user32
user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = ctypes.c_bool

class NativeVideoWidget(QtWidgets.QWidget):
    """Container for embedded scrcpy Win32 video window."""
    def __init__(self, parent=None):
        super().__init__(parent)
        # Only this widget needs its own HWND. Native ancestors would add extra window layers
        # that can end up painted over the video.
        self.setAttribute(QtCore.Qt.WA_DontCreateNativeAncestors, True)
        self.setAttribute(QtCore.Qt.WA_NativeWindow, True)
        self.has_embed = False
        self.message = ""

    def paintEvent(self, event):
        if not self.has_embed:
            painter = QtGui.QPainter(self)
            painter.fillRect(self.rect(), QtGui.QColor(10, 11, 13))
            painter.setPen(QtGui.QColor(theme.MUTED))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter | QtCore.Qt.TextWordWrap, self.message)

class DeviceCard(QtWidgets.QFrame):
    """Card widget representing a single phone handset, containing embedded scrcpy video and controls."""
    master_toggled = QtCore.Signal(str, bool)  # serial, is_master
    slave_toggled = QtCore.Signal(str, bool)   # serial, is_slave
    zoom_toggled = QtCore.Signal(str)          # serial
    lock_requested = QtCore.Signal(str)        # serial
    unlock_requested = QtCore.Signal(str)      # serial
    hide_requested = QtCore.Signal(str)        # serial
    menu_requested = QtCore.Signal(str)        # serial
    tasks_requested = QtCore.Signal(str)       # serial
    pinch_requested = QtCore.Signal(str, bool) # serial, zoom_in
    view_only_toggled = QtCore.Signal(str)     # serial
    drag_moved = QtCore.Signal(str, QtCore.QPoint)    # serial, position on screen
    drag_finished = QtCore.Signal(str, QtCore.QPoint) # serial, position on screen
    resized = QtCore.Signal(str, int, int, int, int) # serial, x, y, w, h

    def __init__(self, device: AndroidDevice, parent=None):
        super().__init__(parent)
        self.device = device
        self.view_only = False
        self._drag_from = None  # where the title row was pressed
        self._dragging = False
        self.aspect_ratio = (device.width / device.height) if (device.width and device.height) else (9 / 19.5)

        # Row heights below + spacing + margins must add up to CARD_CHROME_H (see set_phone_size)
        self.layout = QtWidgets.QVBoxLayout(self)
        self.layout.setContentsMargins(4, 4, 4, 4)  # plus the 2px stylesheet border
        self.layout.setSpacing(4)

        # Row 1: connection icon, name, Master/Slave switch, status dot
        h1 = QtWidgets.QHBoxLayout()
        h1.setSpacing(4)
        self.lbl_conn = QtWidgets.QLabel()
        self.lbl_conn.setFixedSize(16, 22)
        self.lbl_conn.setPixmap(theme.pixmap(device.connection_type, theme.MUTED, 14))
        self.lbl_conn.setToolTip(f"Kết nối: {theme.CONNECTION_LABELS[device.connection_type]}")
        h1.addWidget(self.lbl_conn)
        self.lbl_title = theme.ElidedLabel()
        self.lbl_title.setObjectName("title")
        self.lbl_title.setFixedHeight(22)
        self.lbl_title.setCursor(QtCore.Qt.OpenHandCursor)
        self.update_title()
        h1.addWidget(self.lbl_title, 1)
        # One switch with two halves: Master (only one phone can have it) and Slave (on/off)
        role = QtWidgets.QHBoxLayout()
        role.setSpacing(0)
        self.btn_master = self._role_button("left", self._on_master_clicked)
        self.btn_slave = self._role_button("right", self._on_slave_clicked)
        role.addWidget(self.btn_master)
        role.addWidget(self.btn_slave)
        h1.addLayout(role)
        self.lbl_status = QtWidgets.QLabel("●")
        self.lbl_status.setObjectName("status")
        self.lbl_status.setFixedHeight(22)
        h1.addWidget(self.lbl_status)
        self.layout.addLayout(h1)

        # Native Video container (Win32 SetParent)
        self.container = NativeVideoWidget(self)
        self.layout.addWidget(self.container, 0, QtCore.Qt.AlignCenter)

        # Row 2: actions for this phone only
        h3 = QtWidgets.QHBoxLayout()
        h3.setSpacing(1)
        self.btn_lock = self._icon_button("lock", "Khóa (tắt) màn hình phone này", self.lock_requested)
        self.btn_unlock = self._icon_button("unlock", "Mở sáng màn hình phone này", self.unlock_requested)
        self.btn_tasks = self._icon_button("tasks", "Đa nhiệm: chuyển hoặc đóng ứng dụng", self.tasks_requested)
        self.btn_hide = self._icon_button("hide", "Ẩn phone này khỏi cửa sổ (hiện lại trong menu Phone)", self.hide_requested)
        self.btn_zoom = self._icon_button("enlarge", "Phóng to phone này 30%", self.zoom_toggled)
        self.btn_view_only = self._icon_button("eye", "", self.view_only_toggled)
        self.btn_pinch_out = self._icon_button("zoom_out", "Thu nhỏ nội dung trên phone (chụm hai ngón)", None)
        self.btn_pinch_in = self._icon_button("zoom_in", "Phóng to nội dung trên phone (tách hai ngón)", None)
        self.btn_pinch_out.clicked.connect(lambda: self.pinch_requested.emit(self.device.serial, False))
        self.btn_pinch_in.clicked.connect(lambda: self.pinch_requested.emit(self.device.serial, True))
        for btn in (self.btn_view_only, self.btn_pinch_out, self.btn_pinch_in, self.btn_tasks,
                    self.btn_lock, self.btn_unlock, self.btn_hide, self.btn_zoom):
            btn.setFixedHeight(26)
            btn.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
            h3.addWidget(btn, 1)
        self.layout.addLayout(h3)

        # Initial default dimensions
        self.status = ""
        self.update_status("READY", theme.MUTED)
        self.set_phone_size(240, int(240 / self.aspect_ratio))
        self.set_view_only(False)
        self._update_buttons()
        self._update_border()

    def _role_button(self, segment: str, on_click) -> QtWidgets.QPushButton:
        btn = QtWidgets.QPushButton()
        btn.setFixedHeight(20)
        btn.setProperty("segment", segment)
        btn.setFocusPolicy(QtCore.Qt.NoFocus)
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        btn.clicked.connect(on_click)
        return btn

    def contextMenuEvent(self, event):
        # Right clicks on the video itself never reach Qt: PCMouseCapture reports those
        self.menu_requested.emit(self.device.serial)
        event.accept()

    # Dragging starts on the title row; the video below it belongs to the phone
    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and event.position().y() < self.container.y():
            self._drag_from = event.globalPosition().toPoint()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_from is None:
            return super().mouseMoveEvent(event)
        pos = event.globalPosition().toPoint()
        if (pos - self._drag_from).manhattanLength() >= QtWidgets.QApplication.startDragDistance():
            self._dragging = True
        if self._dragging:
            self.drag_moved.emit(self.device.serial, pos)

    def mouseReleaseEvent(self, event):
        if event.button() != QtCore.Qt.LeftButton or self._drag_from is None:
            return super().mouseReleaseEvent(event)
        was_dragging, self._drag_from, self._dragging = self._dragging, None, False
        if was_dragging:
            self.drag_finished.emit(self.device.serial, event.globalPosition().toPoint())

    def set_drag_state(self, state: str):
        """'source' while this card is dragged, 'target' while another one is held over it, else ''."""
        theme.set_prop(self, "drag", state)

    def _icon_button(self, icon_name: str, tip: str, signal) -> QtWidgets.QPushButton:
        btn = QtWidgets.QPushButton()
        btn.setIcon(theme.icon(icon_name))
        btn.setProperty("kind", "icon")
        btn.setToolTip(tip)
        btn.setFocusPolicy(QtCore.Qt.NoFocus)
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        if signal is not None:
            btn.clicked.connect(lambda: signal.emit(self.device.serial))
        return btn

    def set_view_only(self, on: bool):
        """Shows whether this phone refuses input from the PC."""
        self.view_only = on
        for btn in (self.btn_pinch_out, self.btn_pinch_in, self.btn_tasks, self.btn_lock, self.btn_unlock):
            btn.setEnabled(not on)
        self.btn_view_only.setToolTip("Đang chỉ xem: bấm để cho phép thao tác từ PC" if on
                                      else "Chỉ xem: chặn mọi thao tác từ PC lên phone này")
        theme.set_prop(self.btn_view_only, "active", "viewonly" if on else "")
        theme.set_prop(self, "viewonly", "true" if on else "")
        self.update_title()

    def set_zoomed(self, zoomed: bool):
        self.btn_zoom.setIcon(theme.icon("shrink" if zoomed else "enlarge"))
        self.btn_zoom.setToolTip("Thu về kích thước thường" if zoomed else "Phóng to phone này 30%")
        theme.set_prop(self.btn_zoom, "active", "zoom" if zoomed else "")

    def set_phone_size(self, fit_w: int, fit_h: int):
        """Sets container and card size so the card wraps snugly around the phone screen."""
        if self.container.width() == fit_w and self.container.height() == fit_h:
            return
        self.container.setFixedSize(fit_w, fit_h)
        self.setFixedSize(fit_w + CARD_CHROME_W, fit_h + CARD_CHROME_H)
        self._update_buttons()
        self.layout.activate()
        self.resized.emit(self.device.serial, 0, 0, fit_w, fit_h)

    def set_embedded(self, embedded: bool):
        """Sets embedding status on the container widget."""
        self.container.has_embed = embedded
        self.container.update()

    def clear_embed(self):
        """Cleanup placeholder and redraw clean dark background when mirroring stops."""
        self.set_embedded(False)

    def get_container_win_id(self) -> int:
        return int(self.container.winId())

    def get_container_screen_geometry(self) -> QtCore.QRect:
        cid = self.get_container_win_id()
        c_rect = wintypes.RECT()
        if user32.GetWindowRect(cid, ctypes.byref(c_rect)):
            return QtCore.QRect(c_rect.left, c_rect.top, c_rect.right - c_rect.left, c_rect.bottom - c_rect.top)
        pos = self.container.mapToGlobal(QtCore.QPoint(0, 0))
        return QtCore.QRect(pos.x(), pos.y(), self.container.width(), self.container.height())

    def update_title(self):
        """Updates the displayed card title using custom name if set, otherwise device model."""
        self.lbl_title.setText(self.device.display_name + (" [Chỉ xem]" if self.view_only else ""))
        self.lbl_title.setToolTip(f"{self.device.display_name} ({self.device.model} | {self.device.serial})\n"
                                  "Kéo tên phone thả vào phone khác để đổi chỗ")

    def update_status(self, text: str, color: str = theme.GREEN):
        self.status = text
        self.lbl_status.setStyleSheet(f"color: {color};")
        self.lbl_status.setToolTip(text)
        self.container.message = "" if text == "LIVE" else text
        self.container.update()

    def _on_master_clicked(self):
        if not self.device.is_master:
            self.master_toggled.emit(self.device.serial, True)

    def _on_slave_clicked(self):
        if not self.device.is_master:
            new_state = not self.device.is_slave
            self.slave_toggled.emit(self.device.serial, new_state)

    def set_master_state(self, is_master: bool):
        self.device.is_master = is_master
        if is_master:
            self.device.is_slave = False
        self._update_buttons()
        self._update_border()

    def set_slave_state(self, is_slave: bool):
        if not self.device.is_master:
            self.device.is_slave = is_slave
        self._update_buttons()
        self._update_border()

    def _update_buttons(self):
        """Updates text, style, and enabled state of Master and Slave buttons."""
        master, slave = self.device.is_master, self.device.is_slave
        roomy = self.container.width() >= 230
        self.btn_master.setText("Master" if roomy else "M")
        self.btn_slave.setText("Slave" if roomy else "S")
        for btn, wide in ((self.btn_master, 50), (self.btn_slave, 44)):
            btn.setFixedWidth(wide if roomy else 22)
        self.btn_master.setToolTip("Phone này đang là Master" if master else "Đặt phone này làm Master")
        self.btn_slave.setToolTip("Master không thể là Slave" if master
                                  else ("Bỏ Slave" if slave else "Chọn làm Slave để nhận thao tác từ Master"))
        self.btn_slave.setEnabled(not master)
        theme.set_prop(self.btn_master, "active", "master" if master else "")
        theme.set_prop(self.btn_slave, "active", "slave" if slave and not master else "")

    def _update_border(self):
        role = "master" if self.device.is_master else ("slave" if self.device.is_slave else "")
        theme.set_prop(self, "role", role)
