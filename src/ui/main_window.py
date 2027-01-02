# src/ui/main_window.py
import os
import ctypes
from ctypes import wintypes
from typing import Dict, Optional, List
import shiboken6
from PySide6 import QtCore, QtGui, QtWidgets

from src import APP_NAME
from src.core.device_manager import DeviceManager, AndroidDevice
from src.core.scrcpy_manager import ScrcpyManager
from src.core.input_dispatcher import InputDispatcher
from src.core.input_capture import PCMouseCapture, PCKeyboardCapture, PhysicalTouchCapture
from src.core.pinch import PinchManager
from src.core.touch_decoder import TouchEvent
from src.core.wifi_reconnect import WifiReconnector
from src.ui import phone_layout, theme
from src.ui.device_card import DeviceCard
from src.ui.phone_dialogs import PhoneFileDialog, TaskPanel, TaskRunner, Toast
from src.core.device_actions import DeviceActions

import threading

WM_SIZING = 0x0214
WM_EXITSIZEMOVE = 0x0232
WMSZ_LEFT, WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT, WMSZ_BOTTOM, WMSZ_BOTTOMLEFT = 1, 3, 4, 5, 6, 7

MIN_WINDOW_W = 300
MIN_PHONE_H = 200          # smallest video height the window can be dragged to
DEFAULT_PHONE_H = 620      # preferred video height until the user drags the window
CONNECTION_TYPES = ("usb", "wifi", "emulator")

class StayOpenMenu(QtWidgets.QMenu):
    """Menu that stays open when a checkable entry is clicked, so several can be toggled in a row."""
    def mouseReleaseEvent(self, event):
        action = self.actionAt(event.position().toPoint())
        if action and action.isCheckable() and action.isEnabled():
            action.trigger()
        else:
            super().mouseReleaseEvent(event)

class BackgroundScanner(QtCore.QObject):
    """Asynchronous worker that scans devices in a background thread to prevent GUI freezes."""
    scan_completed = QtCore.Signal(list)

    def __init__(self, device_manager: DeviceManager):
        super().__init__()
        self.device_manager = device_manager
        self._running = False

    def trigger_scan(self):
        if self._running:
            return
        self._running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            devs = self.device_manager.discover_devices()
            self.scan_completed.emit(devs)
        except Exception:
            pass
        finally:
            self._running = False

class FlowLayout(QtWidgets.QLayout):
    """Responsive flow layout that wraps toolbar controls onto new rows when narrow."""
    def __init__(self, parent=None, margin=0, spacing=6):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items: List[QtWidgets.QLayoutItem] = []

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return QtCore.Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QtCore.QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self._items:
            if item.widget() and item.widget().isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0
        for item in self._items:
            w = item.widget()
            if w and w.isHidden():
                continue
            sz = item.sizeHint()
            next_x = x + sz.width() + self._spacing
            if next_x - self._spacing > eff.right() and line_height > 0:
                x = eff.x()
                y = y + line_height + self._spacing
                next_x = x + sz.width() + self._spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), sz))
            x = next_x
            line_height = max(line_height, sz.height())
        return y + line_height - rect.y() + m.bottom()


class MainWindow(QtWidgets.QMainWindow):
    """The TouchFleet main window."""
    wifi_connected = QtCore.Signal()  # emitted from the Wi-Fi reconnect thread
    pinch_failed = QtCore.Signal(str, str)  # serial, error; emitted from the pinch threads

    def __init__(self, adb_path: str, scrcpy_path: str, mock_mode: bool = False):
        super().__init__()
        self.adb_path = adb_path
        self.scrcpy_path = scrcpy_path
        self.mock_mode = mock_mode

        self.setWindowTitle(APP_NAME)
        # No maximize button: the window already sizes itself to the phones shown
        self.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.CustomizeWindowHint | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowSystemMenuHint | QtCore.Qt.WindowMinimizeButtonHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setStyleSheet(theme.STYLESHEET)

        # Core managers
        self.device_manager = DeviceManager(self.adb_path)
        self.scrcpy_manager = ScrcpyManager(self.scrcpy_path, self.adb_path)
        self.dispatcher = InputDispatcher(self.adb_path, mock_mode=self.mock_mode)

        self.pinch_manager = PinchManager(self.scrcpy_manager.scrcpy_path, self.scrcpy_manager.adb_path,
                                          self.pinch_failed.emit)
        self.pinch_failed.connect(lambda s, err: self._notify(s, f"Không zoom được: {err}"))
        if not self.mock_mode:
            self.dispatcher.view_only = self.device_manager.load_view_only()

        # Input capture
        self.mouse_capture = PCMouseCapture(self._on_pc_gesture)
        self.mouse_capture.on_context = self._on_video_right_click
        self.mouse_capture.is_blocked = self._popup_open
        # Later, so Windows has first done its own part of the click
        self.mouse_capture.on_press = lambda: QtCore.QTimer.singleShot(50, self._bring_to_front)
        self.keyboard_capture = PCKeyboardCapture(self._on_pc_key_event)
        self.touch_capture = PhysicalTouchCapture(self.adb_path, self._on_physical_touch)

        self.cards: Dict[str, DeviceCard] = {}
        self.missed_scans: Dict[str, int] = {}
        self._launching_serials: set = set()
        self.master_serial: Optional[str] = None
        self.last_active_serial: Optional[str] = None
        self.is_viewing = False
        self._user_stopped_views = False
        self.zoomed_serial: Optional[str] = None

        # Which phones are shown
        self.hidden_serials: set = set()
        self.enabled_types: set = set(CONNECTION_TYPES)
        # Every phone ever shown, in layout order; a phone that comes back gets its old place
        self.phone_order: List[str] = [] if self.mock_mode else self.device_manager.load_phone_order()
        self._drag_hint: Optional[Toast] = None  # follows the mouse while a phone is dragged
        self._shown: List[str] = []

        # Phones whose view is switched off on the PC only (the phone itself keeps running)
        self.paused_serials: set = set()
        self.tasks = TaskRunner(self)
        self._apps: Dict[str, list] = {}      # serial -> installed apps (names are slow to read)
        self._toasts: Dict[str, Toast] = {}

        # Layout state (see phone_layout)
        self.preferred_phone_h: Optional[float] = None  # set when the user drags the window size
        self._base = 0.0       # what _unit would be with nothing zoomed
        self._unit = 0.0       # current video height of a normal phone
        self._zoom_k = 1.0     # zoomed/normal height ratio
        self._drag_unit: Optional[float] = None  # unit when the current border drag started

        # Each launch gets a new number; callbacks of older launches for the same phone stop themselves
        self._launch_gen: Dict[str, int] = {}

        self._init_ui()

        # Background asynchronous scanner
        self.scanner = BackgroundScanner(self.device_manager)
        self.scanner.scan_completed.connect(self._on_devices_scanned)

        # Not in mock mode, which must leave adb and the saved phones alone
        self.wifi: Optional[WifiReconnector] = None
        if not self.mock_mode:
            self.wifi_connected.connect(self.scanner.trigger_scan)
            folder = os.path.dirname(self.device_manager.names_file)
            self.wifi = WifiReconnector(self.adb_path, os.path.join(folder, "wifi_phones.json"),
                                        self.wifi_connected.emit, known=self.device_manager.custom_names)
            self.scanner.scan_completed.connect(lambda devs: self.wifi.update(d.serial for d in devs))

        # Update geometry timer for mouse hook (monitors Master container position on screen)
        # 250ms is plenty for mouse routing without wasting CPU cycles
        self.geom_timer = QtCore.QTimer(self)
        self.geom_timer.timeout.connect(self._sync_master_screen_rect)
        self.geom_timer.start(250)

        # Keeps every LIVE view really on screen: re-docks displaced windows, relaunches dead ones
        self.health_timer = QtCore.QTimer(self)
        self.health_timer.timeout.connect(self._check_views)
        self.health_timer.start(1000)

        # Initial device discovery (non-blocking so window renders cleanly before scrcpy launches)
        QtCore.QTimer.singleShot(50, self.scanner.trigger_scan)
        QtCore.QTimer.singleShot(1500, self.scanner.trigger_scan)
        QtCore.QTimer.singleShot(3500, self.scanner.trigger_scan)

        # Background auto-discovery timer (runs non-blocking off GUI thread every 6s)
        self.scan_timer = QtCore.QTimer(self)
        self.scan_timer.timeout.connect(self.scanner.trigger_scan)
        self.scan_timer.start(6000)

    def _init_ui(self):
        # Children are positioned by hand in _relayout() so the window can hug the phones exactly
        central = QtWidgets.QWidget(self)
        central.setObjectName("central")
        self.setCentralWidget(central)

        self.header = QtWidgets.QWidget(central)
        self.header.setObjectName("header")
        self.toolbar = FlowLayout(self.header, margin=phone_layout.MARGIN, spacing=5)

        self.btn_refresh = self._tool_button("Quét", "refresh", "Quét lại thiết bị ADB")
        # Runs in the background: scanning on the GUI thread would freeze the window
        self.btn_refresh.clicked.connect(lambda: self.scanner.trigger_scan())

        self.btn_toggle_view = self._tool_button("Bật xem", "play", "Bật/tắt hiển thị màn hình tất cả phone")
        self.btn_toggle_view.clicked.connect(self.toggle_all_views)

        self.btn_sync = self._tool_button("SYNC: OFF", "sync", "Đồng bộ thao tác từ Master sang các Slave")
        self.btn_sync.setCheckable(True)
        self.btn_sync.toggled.connect(self._on_sync_toggled)

        self.combo_input_mode = QtWidgets.QComboBox()
        for label, mode in (("Chuột + Chạm", "Both"), ("Chuột PC", "PC Mouse"), ("Chạm tay", "Physical Touch")):
            self.combo_input_mode.addItem(label, mode)
        self.combo_input_mode.setFixedHeight(28)
        self.combo_input_mode.setFocusPolicy(QtCore.Qt.NoFocus)
        self.combo_input_mode.setToolTip("Nguồn điều khiển: chuột PC, chạm tay trên Master, hoặc cả hai")
        self.combo_input_mode.currentIndexChanged.connect(
            lambda _: self._on_input_mode_changed(self.combo_input_mode.currentData()))
        self.toolbar.addWidget(self.combo_input_mode)

        # Connection filter
        self.type_chips: Dict[str, QtWidgets.QPushButton] = {}
        for ctype in CONNECTION_TYPES:
            label = theme.CONNECTION_LABELS[ctype]
            chip = self._tool_button(label, ctype, f"Hiện/ẩn các phone kết nối qua {label}")
            chip.setProperty("kind", "chip")
            chip.setCheckable(True)
            chip.setChecked(True)
            chip.clicked.connect(lambda checked, t=ctype: self.set_type_enabled(t, checked))
            self.type_chips[ctype] = chip

        # Show/hide individual phones
        self.btn_phones = QtWidgets.QToolButton()
        self.btn_phones.setIcon(theme.icon("eye"))
        self.btn_phones.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.btn_phones.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.btn_phones.setFixedHeight(28)
        self.btn_phones.setFocusPolicy(QtCore.Qt.NoFocus)
        self.btn_phones.setToolTip("Chọn phone muốn hiện hoặc ẩn")
        self.phones_menu = StayOpenMenu(self)
        self.phones_menu.aboutToShow.connect(self._rebuild_phones_menu)
        self.btn_phones.setMenu(self.phones_menu)
        self.toolbar.addWidget(self.btn_phones)

        self.lbl_info = theme.ElidedLabel("MASTER: None | SLAVES: 0 [] | SYNC: OFF", central)
        self.lbl_info.setObjectName("info")
        self.lbl_guide = theme.ElidedLabel("", central)
        self.lbl_guide.setObjectName("guide")

        self.phone_area = QtWidgets.QWidget(central)
        self.phone_area.setObjectName("phoneArea")
        self.lbl_empty = QtWidgets.QLabel("Chưa có phone nào kết nối.\nCắm USB hoặc kết nối ADB qua Wi-Fi, app sẽ tự nhận.", self.phone_area)
        self.lbl_empty.setObjectName("empty")
        self.lbl_empty.setAlignment(QtCore.Qt.AlignCenter)
        self.lbl_empty.setWordWrap(True)

        self._update_filter_controls()
        self.setMinimumSize(MIN_WINDOW_W, 320)
        self.resize(420, 480)

    def _tool_button(self, text: str, icon_name: str, tip: str) -> QtWidgets.QPushButton:
        btn = QtWidgets.QPushButton(theme.icon(icon_name), text)
        btn.setFixedHeight(28)
        btn.setToolTip(tip)
        btn.setFocusPolicy(QtCore.Qt.NoFocus)  # Space/Enter are typed into the phone, not the toolbar
        self.toolbar.addWidget(btn)
        return btn

    def _on_devices_scanned(self, devs: list):
        """Callback from background scanner thread, safely dispatched on GUI thread."""
        self.refresh_devices(devices=devs)

    def refresh_devices(self, devices: Optional[List[AndroidDevice]] = None):
        """Scans connected devices and updates the grid. Can receive pre-scanned devices from background worker."""
        if devices is None:
            devices = self.device_manager.discover_devices()
        active_devices = [d for d in devices if getattr(d, 'is_online', True)]
        current_serials = set(self.cards.keys())
        discovered_serials = {d.serial for d in active_devices}

        # Remove cards no longer present (requiring 3 consecutive missed scans to prevent transient ADB timeouts from wiping cards)
        for s in current_serials:
            if s not in discovered_serials:
                self.missed_scans[s] = self.missed_scans.get(s, 0) + 1
            else:
                self.missed_scans[s] = 0

        removed_any = False
        for s in list(current_serials - discovered_serials):
            if self.missed_scans.get(s, 0) >= 3:
                card = self.cards.pop(s)
                card.hide()
                toast = self._toasts.pop(s, None)
                if toast:
                    toast.deleteLater()
                if self._drag_hint and self._drag_hint.property("serial") == s:
                    self._end_drag()
                self._apps.pop(s, None)
                self._shown = [x for x in self._shown if x != s]
                card.deleteLater()
                self._launch_gen.pop(s, None)
                self._launching_serials.discard(s)
                self.scrcpy_manager.stop_mirror(s)
                self.pinch_manager.stop(s)
                self.mouse_capture.remove_device_geometry(s)
                self.missed_scans.pop(s, None)
                removed_any = True

        newly_added = []
        # Add or update cards
        for dev in active_devices:
            self.dispatcher.register_device(
                dev.serial, dev.width, dev.height, dev.orientation,
                adb_port=dev.adb_port, top_inset=dev.top_inset, bottom_inset=dev.bottom_inset
            )
            if dev.serial not in self.cards:
                card = DeviceCard(dev, self.phone_area)
                card.master_toggled.connect(self._on_card_master_toggled)
                card.slave_toggled.connect(self._on_card_slave_toggled)
                card.zoom_toggled.connect(self.toggle_zoom)
                card.lock_requested.connect(self.lock_phone)
                card.unlock_requested.connect(self.unlock_phone)
                card.hide_requested.connect(lambda ser: self.set_phone_hidden(ser, True))
                card.menu_requested.connect(self.show_phone_menu)
                card.tasks_requested.connect(self.show_task_panel)
                card.pinch_requested.connect(self.pinch_phone)
                card.view_only_toggled.connect(lambda ser: self.set_view_only([ser], not self.is_view_only(ser)))
                card.set_view_only(self.is_view_only(dev.serial))
                card.drag_moved.connect(self._on_card_dragged)
                card.drag_finished.connect(self._on_card_dropped)
                card.resized.connect(self._on_card_resized)
                self.cards[dev.serial] = card
                newly_added.append(dev.serial)

        if newly_added:
            self._order_cards()

        # Default Master if none selected and devices exist
        if (not self.master_serial or self.master_serial not in self.cards) and active_devices:
            preferred = next((d for d in active_devices if d.touch_device_node), active_devices[0])
            self._select_master(preferred.serial)

        if newly_added or removed_any:
            self._apply_visibility()
        self._update_status_bar()

        # Safely ensure physical touch capture on Master is active without thrashing
        if self.master_serial and self.dispatcher.input_mode in ("Both", "Physical Touch"):
            if not self.touch_capture.is_running():
                self._update_physical_touch_state()

        # Automatically start live views if devices exist and not viewing yet
        if active_devices and not self.is_viewing and not self._user_stopped_views:
            QtCore.QTimer.singleShot(250, self.start_all_views)
        elif self.is_viewing:
            # Launch views for newly connected phones AND auto-heal any dead/port-changed/stalled streams
            to_launch = []
            for dev in active_devices:
                s = dev.serial
                if s in self._launching_serials or s in self.paused_serials:
                    continue
                inst = self.scrcpy_manager.instances.get(s)
                needs_launch = (
                    s in newly_added
                    or not self.scrcpy_manager.is_alive(s)
                    or (inst is not None and inst.adb_port != dev.adb_port)
                )
                if needs_launch:
                    to_launch.append(s)

            for idx, s in enumerate(to_launch):
                self._begin_launch(s, idx * 450)

    # --- Which phones are shown -------------------------------------------------------------

    def _connection_type(self, serial: str) -> str:
        return self.cards[serial].device.connection_type

    def _order_cards(self):
        """Puts the cards in the saved order, with phones never seen before at the end."""
        new = [s for s in self.cards if s not in self.phone_order]
        if new:
            self.phone_order += new
            self._save_order()
        place = {s: i for i, s in enumerate(self.phone_order)}
        cards = sorted(self.cards.items(), key=lambda item: place[item[0]])
        self.cards.clear()
        self.cards.update(cards)

    def _save_order(self):
        if not self.mock_mode:
            self.device_manager.save_phone_order(self.phone_order)

    def swap_phones(self, a: str, b: str):
        """Exchanges the places of two phones and remembers it."""
        if a == b or a not in self.cards or b not in self.cards:
            return
        i, j = self.phone_order.index(a), self.phone_order.index(b)
        self.phone_order[i], self.phone_order[j] = b, a
        self._save_order()
        self._order_cards()
        self._apply_visibility()
        self._sync_master_screen_rect()  # at once, so a click cannot reach the phone that was here before

    def _card_at(self, global_pos: QtCore.QPoint) -> Optional[str]:
        pos = self.phone_area.mapFromGlobal(global_pos)
        return next((s for s in self._shown if self.cards[s].geometry().contains(pos)), None)

    def _on_card_dragged(self, serial: str, global_pos: QtCore.QPoint):
        if not self._drag_hint:
            # A window of its own: a normal widget would be hidden behind the videos
            self._drag_hint = Toast(self)
            self._drag_hint.setWordWrap(False)
            self._drag_hint.setProperty("serial", serial)
        target = self._card_at(global_pos)
        for s, card in self.cards.items():
            card.set_drag_state("source" if s == serial else "target" if s == target else "")
        swap = target and target != serial
        self._drag_hint.setText(f"{self._name(serial)}  ⇄  {self._name(target)}" if swap else self._name(serial))
        self._drag_hint.adjustSize()
        self._drag_hint.move(global_pos + QtCore.QPoint(14, 16))
        self._drag_hint.show()

    def _end_drag(self):
        if self._drag_hint:
            self._drag_hint.hide()
            self._drag_hint.deleteLater()
            self._drag_hint = None
        for card in self.cards.values():
            card.set_drag_state("")

    def _on_card_dropped(self, serial: str, global_pos: QtCore.QPoint):
        target = self._card_at(global_pos)
        self._end_drag()
        if target:
            self.swap_phones(serial, target)

    def _wanted(self, hidden: set, types: set) -> List[str]:
        return [s for s in self.cards if s not in hidden and self._connection_type(s) in types]

    def visible_serials(self) -> List[str]:
        return list(self._shown)

    def set_phone_hidden(self, serial: str, hidden: bool) -> bool:
        """Hides or shows one phone. Refused (returns False) if no phone would be left."""
        if serial not in self.cards:
            return False
        new_hidden = set(self.hidden_serials)
        types = set(self.enabled_types)
        if hidden:
            new_hidden.add(serial)
        else:
            new_hidden.discard(serial)
            types.add(self._connection_type(serial))  # showing a phone must win over the filter
        return self._set_visibility(new_hidden, types)

    def set_type_enabled(self, ctype: str, enabled: bool) -> bool:
        """Turns one connection filter on or off. Refused if no phone would be left."""
        types = set(self.enabled_types)
        if enabled:
            types.add(ctype)
        else:
            types.discard(ctype)
        return self._set_visibility(set(self.hidden_serials), types)

    def show_all_phones(self):
        self._set_visibility(set(), set(CONNECTION_TYPES))

    def _set_visibility(self, hidden: set, types: set) -> bool:
        if self.cards and not self._wanted(hidden, types):
            self._update_filter_controls()  # puts the clicked control back
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), "Phải để hiện ít nhất 1 phone", self)
            return False
        self.hidden_serials, self.enabled_types = hidden, types
        self._apply_visibility()
        return True

    def _apply_visibility(self):
        """Shows/hides cards to match the filters, then refits the window."""
        shown = self._wanted(self.hidden_serials, self.enabled_types)
        if self.cards and not shown:
            # The last shown phone was unplugged: never leave an empty window while others are connected
            self.hidden_serials -= set(self.cards)
            self.enabled_types |= {self._connection_type(s) for s in self.cards}
            shown = list(self.cards)
        self._shown = shown
        if self.zoomed_serial not in shown:
            self.zoomed_serial = None
        if self.last_active_serial not in shown:
            self.last_active_serial = None  # don't type into a phone that is not on screen
        for s, card in self.cards.items():
            card.setVisible(s in shown)
            card.set_zoomed(s == self.zoomed_serial)
            if s not in shown:
                self.mouse_capture.remove_device_geometry(s)
        self.lbl_empty.setVisible(not self.cards)
        self._update_filter_controls()
        self._autofit_window()

    def _update_filter_controls(self):
        counts = {t: 0 for t in CONNECTION_TYPES}
        for s in self.cards:
            counts[self._connection_type(s)] += 1
        for t, chip in self.type_chips.items():
            chip.setText(f"{theme.CONNECTION_LABELS[t]} {counts[t]}")
            chip.setVisible(counts[t] > 0)
            chip.setChecked(t in self.enabled_types)
        self.btn_phones.setText(f"Phone {len(self._shown)}/{len(self.cards)}")
        for s, action in getattr(self, "_phone_actions", {}).items():
            action.setChecked(s in self._shown)
        self.toolbar.invalidate()

    def _rebuild_phones_menu(self):
        self.phones_menu.clear()
        self._phone_actions: Dict[str, QtGui.QAction] = {}
        self.phones_menu.addAction("Hiện tất cả").triggered.connect(lambda: self.show_all_phones())
        self.phones_menu.addAction("Chỉ xem tất cả").triggered.connect(lambda: self.set_view_only(self.cards, True))
        self.phones_menu.addAction("Cho thao tác tất cả").triggered.connect(lambda: self.set_view_only(self.cards, False))
        if self.wifi:
            auto = self.phones_menu.addAction("Tự nối lại phone Wi-Fi")
            auto.setCheckable(True)
            auto.setChecked(self.wifi.enabled)
            auto.triggered.connect(self.wifi.set_enabled)
        self.phones_menu.addSeparator()
        for s, card in self.cards.items():
            label = f"{card.device.display_name}  ·  {theme.CONNECTION_LABELS[self._connection_type(s)]}"
            action = self.phones_menu.addAction(label.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(s in self._shown)
            action.triggered.connect(lambda checked, ser=s: self.set_phone_hidden(ser, not checked))
            self._phone_actions[s] = action

    # --- Layout -----------------------------------------------------------------------------

    def _aspects(self) -> List[float]:
        return [self.cards[s].aspect_ratio for s in self._shown]

    def _zoom_index(self) -> Optional[int]:
        return self._shown.index(self.zoomed_serial) if self.zoomed_serial in self._shown else None

    def _header_height(self, width: int) -> int:
        h = self.toolbar.heightForWidth(width) + 18
        return h if self.lbl_guide.isHidden() else h + 18

    def _screen_limits(self):
        """(available screen rect, max client width, max client height)"""
        screen = self.screen() or QtGui.QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        frame = self.frameGeometry().size() - self.size()
        # Before the first show the frame size is unknown, so assume a normal title bar
        return avail, avail.width() - max(frame.width(), 4), avail.height() - max(frame.height(), 34)

    def _hug_size(self, rows: int, unit: float):
        unit = int(unit)
        _, w, h = phone_layout.place(self._aspects(), rows, unit, self._zoom_index(), self._zoom_k)
        w = max(MIN_WINDOW_W, w)
        return w, h + self._header_height(w)

    def _autofit_window(self, keep_base: bool = False):
        """Picks the phone size for the shown phones and shrinks/grows the window to hug them.

        keep_base: stay at the current un-zoomed phone size (used when only the zoom changes).
        """
        kept = self._base if keep_base else 0
        if not self._shown:
            self._relayout()
            return
        avail, max_w, max_h = self._screen_limits()
        aspects = self._aspects()
        width = max_w
        for _ in range(6):  # a narrower window can wrap the toolbar, which leaves less height
            body_h = max_h - self._header_height(width)
            # By default leave enough screen height for the magnifier to really add 30%
            roomy_h = (body_h - 2 * phone_layout.MARGIN - phone_layout.CARD_CHROME_H) / phone_layout.ZOOM_FACTOR
            preferred = kept or self.preferred_phone_h or min(DEFAULT_PHONE_H, roomy_h)
            rows = phone_layout.best_rows(aspects, max_w, body_h)
            base = min(preferred, phone_layout.fit_whole(aspects, rows, max_w, body_h))
            self._base = base
            self._zoom_k = self._pick_zoom_ratio(max_w, body_h, rows, base)
            unit = min(base, phone_layout.fit_whole(aspects, rows, max_w, body_h, self._zoom_index(), self._zoom_k))
            w, h = self._hug_size(rows, unit)
            if w == width:
                break
            width = w

        if self.size() != QtCore.QSize(w, h):
            self.resize(w, h)
        # Keep the grown window on screen
        frame = self.frameGeometry()
        x = max(avail.left(), min(frame.x(), avail.right() + 1 - frame.width()))
        y = max(avail.top(), min(frame.y(), avail.bottom() + 1 - frame.height()))
        if self.isVisible() and (x, y) != (frame.x(), frame.y()):
            self.move(x, y)
        self._relayout()

    def _pick_zoom_ratio(self, max_w: float, body_h: float, rows: Optional[int] = None, base: Optional[float] = None) -> float:
        idx = self._zoom_index()
        if idx is None:
            return 1.0
        aspects = self._aspects()
        rows = rows or phone_layout.best_rows(aspects, max_w, body_h)
        base = base or phone_layout.fit_unit(aspects, rows, max_w, body_h)
        return phone_layout.zoom_ratio(aspects, rows, idx, base, max_w, body_h)

    def _relayout(self):
        """Fits the shown cards into the current window size."""
        w, h = self.width(), self.height()
        head = self._header_height(w)
        tools = self.toolbar.heightForWidth(w)
        m = phone_layout.MARGIN + 2
        self.header.setGeometry(0, 0, w, tools)
        self.lbl_info.setGeometry(m, tools, w - 2 * m, 18)
        self.lbl_guide.setGeometry(m, tools + 18, w - 2 * m, 18)
        self.phone_area.setGeometry(0, head, w, max(1, h - head))
        self.lbl_empty.setGeometry(self.phone_area.rect().adjusted(16, 16, -16, -16))
        if not self._shown:
            return

        aspects, zi, k = self._aspects(), self._zoom_index(), self._zoom_k
        body_h = h - head
        rows = phone_layout.best_rows(aspects, w, body_h)
        self._unit = phone_layout.fit_whole(aspects, rows, w, body_h, zi, k)
        rects, cw, ch = phone_layout.place(aspects, rows, self._unit, zi, k)
        dx, dy = max(0, (w - cw) // 2), max(0, (body_h - ch) // 2)
        for serial, (x, y, card_w, card_h) in zip(self._shown, rects):
            card = self.cards[serial]
            card.set_phone_size(card_w - phone_layout.CARD_CHROME_W, card_h - phone_layout.CARD_CHROME_H)
            card.move(x + dx, y + dy)
        self._sync_docked_windows()

    def nativeEvent(self, event_type, message):
        try:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_SIZING and self._shown:
                self._constrain_drag(msg.wParam, wintypes.RECT.from_address(msg.lParam))
                return True, 1
            if msg.message == WM_EXITSIZEMOVE and self._drag_unit:
                # Remember the size the user picked, as the size of a phone that is not zoomed
                self.preferred_phone_h = self._base * self._unit / self._drag_unit if self.zoomed_serial else self._unit
                self._base = self.preferred_phone_h
                self._drag_unit = None
        except Exception as e:
            print(f"[MainWindow] nativeEvent error: {e}")
        return super().nativeEvent(event_type, message)

    def _constrain_drag(self, edge: int, rect: wintypes.RECT):
        """While a border is dragged, keeps the window proportional so it always hugs the phones."""
        if self._drag_unit is None:
            self._drag_unit = self._unit
        dpr = self.devicePixelRatioF()
        client = wintypes.RECT()
        outer = wintypes.RECT()
        hwnd = ctypes.c_void_p(int(self.winId()))
        ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(client))
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(outer))
        frame_w = (outer.right - outer.left) - client.right
        frame_h = (outer.bottom - outer.top) - client.bottom

        _, max_w, max_h = self._screen_limits()
        aspects, zi, k = self._aspects(), self._zoom_index(), self._zoom_k
        rows = len({self.cards[s].y() for s in self._shown})
        want_w = (rect.right - rect.left - frame_w) / dpr
        want_h = (rect.bottom - rect.top - frame_h) / dpr
        if edge in (WMSZ_TOP, WMSZ_BOTTOM):
            limit_w, limit_h = max_w, min(want_h, max_h)
        else:
            limit_w, limit_h = min(want_w, max_w), max_h
        w = self.width()
        for _ in range(3):
            unit = phone_layout.fit_whole(aspects, rows, limit_w, limit_h - self._header_height(w), zi, k)
            w, h = self._hug_size(rows, max(MIN_PHONE_H, unit))

        out_w, out_h = round(w * dpr) + frame_w, round(h * dpr) + frame_h
        if edge in (WMSZ_LEFT, WMSZ_TOPLEFT, WMSZ_BOTTOMLEFT):
            rect.left = rect.right - out_w
        else:
            rect.right = rect.left + out_w
        if edge in (WMSZ_TOP, WMSZ_TOPLEFT, WMSZ_TOPRIGHT):
            rect.top = rect.bottom - out_h
        else:
            rect.bottom = rect.top + out_h

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()

    def showEvent(self, event):
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self._autofit_window)  # the real frame size is known now

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.WindowStateChange:
            is_min = self.isMinimized()
            if is_min:
                self.mouse_capture.clear_geometries()
            for s in self.cards:
                self.scrcpy_manager.set_window_visible(s, not is_min)
            if not is_min:
                QtCore.QTimer.singleShot(100, self._autofit_window)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.mouse_capture.clear_geometries()

    def _sync_docked_windows(self):
        if self.is_viewing and not self.isMinimized():
            for s in self._shown:
                self.scrcpy_manager.resize_window(s)

    def toggle_zoom(self, serial: str):
        """Magnifies one phone by 30% (or back). Every other phone stays visible next to it."""
        self.zoomed_serial = None if self.zoomed_serial == serial else serial
        for s, card in self.cards.items():
            card.set_zoomed(s == self.zoomed_serial)
        self._autofit_window(keep_base=True)

    # --- Live views -------------------------------------------------------------------------

    def start_all_views(self):
        """Starts scrcpy mirrors for all devices with staggered launch (idempotent)."""
        if self.is_viewing or not self.cards:
            return
        self._user_stopped_views = False
        self.is_viewing = True
        self.btn_toggle_view.setText("Dừng xem")
        self.btn_toggle_view.setIcon(theme.icon("stop", theme.RED))
        for idx, serial in enumerate(s for s in self.cards if s not in self.paused_serials):
            self._begin_launch(serial, idx * 450)
        self._relayout()

    def stop_all_views(self):
        """Stops all running scrcpy mirrors."""
        if not self.is_viewing:
            return
        self._user_stopped_views = True
        self.is_viewing = False
        self._launching_serials.clear()
        self.btn_toggle_view.setText("Bật xem")
        self.btn_toggle_view.setIcon(theme.icon("play"))
        self.scrcpy_manager.stop_all()
        for serial, card in self.cards.items():
            self._launch_gen[serial] = self._launch_gen.get(serial, 0) + 1
            card.clear_embed()
            card.update_status("STOPPED", theme.MUTED)
        self.paused_serials.clear()
        self._relayout()

    def toggle_all_views(self):
        """Toggles scrcpy mirrors on or off."""
        if not self.is_viewing:
            self.paused_serials.clear()
            self.start_all_views()
        else:
            self.stop_all_views()

    def _begin_launch(self, serial: str, delay_ms: int):
        """Schedules a fresh launch and invalidates any launch still in progress for this phone."""
        gen = self._launch_gen.get(serial, 0) + 1
        self._launch_gen[serial] = gen
        self._launching_serials.add(serial)
        self.cards[serial].clear_embed()
        self.cards[serial].update_status("STARTING...", theme.AMBER)
        QtCore.QTimer.singleShot(delay_ms, lambda: self._launch_card_view(serial, gen))

    def _launch_is_current(self, serial: str, gen: int) -> bool:
        return self.is_viewing and serial in self.cards and self._launch_gen.get(serial) == gen

    def _launch_card_view(self, serial: str, gen: int, retries_left: int = 3):
        if not self._launch_is_current(serial, gen):
            return
        card = self.cards[serial]
        dev = self.device_manager.devices.get(serial)
        adb_port = dev.adb_port if dev else 5037
        if self.scrcpy_manager.start_mirror(serial, card.get_container_win_id(), adb_port=adb_port):
            self._poll_embed_card(serial, gen, retries_left)
        else:
            self._retry_launch(serial, gen, retries_left, "ERROR")

    def _retry_launch(self, serial: str, gen: int, retries_left: int, final_status: str):
        card = self.cards[serial]
        if retries_left > 0:
            card.update_status("RETRYING...", theme.AMBER)
            self.scrcpy_manager.stop_mirror(serial)
            QtCore.QTimer.singleShot(1000, lambda: self._launch_card_view(serial, gen, retries_left - 1))
        else:
            self._launching_serials.discard(serial)
            card.update_status(final_status, theme.RED)

    def _poll_embed_card(self, serial: str, gen: int, retries_left: int):
        """Waits for scrcpy's first frame; ScrcpyManager itself gives up after its own timeout."""
        if not self._launch_is_current(serial, gen):
            return
        card = self.cards[serial]
        status = self.scrcpy_manager.check_and_embed(serial)
        if status == "EMBEDDED":
            self._launching_serials.discard(serial)
            card.set_embedded(True)
            self.scrcpy_manager.resize_window(serial, force=True)
            card.update_status("LIVE", theme.GREEN)
        elif status == "FAILED":
            offline = "not find" in self.scrcpy_manager.get_error(serial).lower()
            self._retry_launch(serial, gen, 0 if offline else retries_left, "OFFLINE" if offline else "FAILED")
        else:
            QtCore.QTimer.singleShot(100, lambda: self._poll_embed_card(serial, gen, retries_left))

    def _check_views(self):
        """Repairs views that claim to be LIVE but are not: moved, detached, or scrcpy died."""
        if not self.is_viewing or self.isMinimized():
            return
        for serial, card in self.cards.items():
            if serial in self._launching_serials or not card.container.has_embed:
                continue
            if self.scrcpy_manager.verify_embed(serial, card.get_container_win_id()) == "DEAD":
                print(f"[MainWindow] View of {serial} died, relaunching")
                self._begin_launch(serial, 0)

    def _on_card_resized(self, serial: str, x: int, y: int, w: int, h: int):
        if self.is_viewing:
            self.scrcpy_manager.resize_window(serial)

    def _update_physical_touch_state(self):
        """Starts/maintains getevent on Master phone when Master is selected and mode includes Physical Touch."""
        should_capture = (
            bool(self.master_serial)
            and self.dispatcher.input_mode in ("Both", "Physical Touch")
        )
        if should_capture:
            dev = self.device_manager.devices.get(self.master_serial)
            if dev and dev.touch_device_node:
                needs_restart = (
                    not self.touch_capture.is_running()
                    or self.touch_capture.master_serial != self.master_serial
                    or getattr(self.touch_capture, "current_port", None) != dev.adb_port
                    or getattr(self.touch_capture, "current_node", None) != dev.touch_device_node
                )
                if needs_restart:
                    self.touch_capture.start_capture(
                        self.master_serial, dev.touch_min_x, dev.touch_max_x, dev.touch_min_y, dev.touch_max_y,
                        target_device_node=dev.touch_device_node,
                        adb_port=dev.adb_port
                    )
        else:
            if self.touch_capture.is_running():
                self.touch_capture.stop_capture()

    def _select_master(self, serial: str):
        # 1. Cancel in-progress mouse tracking gesture
        self.mouse_capture.cancel_tracking()

        self.master_serial = serial
        self.dispatcher.set_master(serial)

        # 2. Update card states: Master cannot be Slave.
        # Other slave states are preserved.
        for s, card in self.cards.items():
            card.set_master_state(s == serial)

        # 3. Update physical touch capture target lazily (only if sync active & slaves selected)
        self._update_physical_touch_state()

        self._update_status_bar()

    def _on_card_master_toggled(self, serial: str, checked: bool):
        if checked:
            self._select_master(serial)

    def _on_card_slave_toggled(self, serial: str, checked: bool):
        self.dispatcher.set_slave(serial, checked)
        if serial in self.cards:
            self.cards[serial].set_slave_state(checked)
        self._update_physical_touch_state()
        self._update_status_bar()

    def _on_sync_toggled(self, checked: bool):
        self.dispatcher.set_sync(checked)
        self._update_physical_touch_state()
        self._update_status_bar()

    def _on_input_mode_changed(self, mode: str):
        self.dispatcher.set_input_mode(mode)
        self._update_physical_touch_state()
        self._update_status_bar()

    def _sync_master_screen_rect(self):
        """Keeps the PC mouse hook informed about ALL phone container positions on screen."""
        if not self.isVisible() or self.isMinimized():
            self.mouse_capture.clear_geometries()
            return

        main_hwnd = int(self.winId())
        self.mouse_capture.set_root_hwnd(main_hwnd)
        self.keyboard_capture.set_root_hwnd(main_hwnd)

        valid_hwnds = {main_hwnd}
        for toast in self._toasts.values():
            if toast.isVisible():
                toast.follow()
        for serial, card in self.cards.items():
            if serial in self.paused_serials:
                self.mouse_capture.remove_device_geometry(serial)  # never tap a screen that is not shown
            elif card.isVisible():
                cid = card.get_container_win_id()
                if cid:
                    valid_hwnds.add(int(cid))
                inst = self.scrcpy_manager.instances.get(serial)
                if inst and inst.hwnd:
                    valid_hwnds.add(int(inst.hwnd))

                rect = card.get_container_screen_geometry()
                dev = self.device_manager.devices.get(serial)
                dev_w = dev.width if dev else 1080
                dev_h = dev.height if dev else 2400
                self.mouse_capture.update_device_geometry(
                    serial, rect.x(), rect.y(), rect.width(), rect.height(), dev_w, dev_h
                )

        self.mouse_capture.update_valid_hwnds(valid_hwnds)
        self.keyboard_capture.update_valid_hwnds(valid_hwnds)

        # Ensure mouse and keyboard hooks are active if window is visible and not minimized
        if self.isVisible() and not self.isMinimized():
            self.mouse_capture.ensure_hook_alive()
            self.keyboard_capture.ensure_hook_alive()

    def lock_phone(self, serial: str):
        """Turns off the screen of this phone only."""
        self.dispatcher.dispatch_lock_screen([serial])

    def unlock_phone(self, serial: str):
        """Wakes and unlocks this phone only."""
        self.dispatcher.dispatch_unlock_screen([serial])

    # --- View only, and zooming the phone's content -----------------------------------------

    def is_view_only(self, serial: str) -> bool:
        return serial in self.dispatcher.view_only

    def set_view_only(self, serials, on: bool):
        """Blocks (or allows again) everything this app sends to these phones. Touching the phone itself still works."""
        serials = list(serials)
        if on:
            self.dispatcher.view_only.update(serials)
        else:
            self.dispatcher.view_only.difference_update(serials)
        for s in serials:
            self.cards[s].set_view_only(on)
        if not self.mock_mode:
            self.device_manager.save_view_only(self.dispatcher.view_only)

    def _remind_view_only(self, serial: str):
        # Deferred: called from the input hooks, which must return at once
        QtCore.QTimer.singleShot(0, lambda: self._notify(
            serial, "Đang chỉ xem. Bấm nút con mắt dưới phone để mở khóa thao tác.", 2500))

    def pinch_phone(self, serial: str, zoom_in: bool):
        """Zooms the content on the phone a little, and on the Slaves too when this is the synced Master."""
        for s in self.dispatcher.pinch_targets(serial):
            dev = self.device_manager.devices.get(s)
            if not self.mock_mode:
                self.pinch_manager.pinch(s, zoom_in, dev.adb_port if dev else 5037)

    # --- Right-click menu -------------------------------------------------------------------

    @staticmethod
    def _popup_open() -> bool:
        return bool(QtWidgets.QApplication.activePopupWidget() or QtWidgets.QApplication.activeModalWidget())

    def _bring_to_front(self):
        """
        A video belongs to another program (scrcpy). If it is the active window, Windows does not raise
        TouchFleet on a click, so this does.
        """
        if self.isMinimized() or not self.isVisible() or self._popup_open():
            return
        user32, hwnd = ctypes.windll.user32, int(self.winId())
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        if user32.GetForegroundWindow() != hwnd:
            user32.SetForegroundWindow(ctypes.c_void_p(hwnd))

    def _on_video_right_click(self, serial: str):
        """From the mouse hook. Before the video is docked, Qt itself reports the right click."""
        card = self.cards.get(serial)
        if card and card.container.has_embed:
            QtCore.QTimer.singleShot(0, lambda: self.show_phone_menu(serial))

    def _actions(self, serial: str) -> DeviceActions:
        dev = self.device_manager.devices.get(serial)
        return DeviceActions(self.adb_path, serial, dev.adb_port if dev else 5037, dry_run=self.mock_mode)

    def _name(self, serial: str) -> str:
        dev = self.device_manager.devices.get(serial)
        return dev.display_name if dev else serial

    def _notify(self, serial: str, text: str, timeout_ms: int = 4000):
        """Shows a message over the phone; timeout 0 keeps it until the next message."""
        card = self.cards.get(serial)
        if not card:
            return
        if serial not in self._toasts:
            self._toasts[serial] = Toast(self)
        anchor = card if card.isVisible() else self.centralWidget()
        prefix = "" if card.isVisible() else f"{self._name(serial)}: "
        self._toasts[serial].show_over(anchor, prefix + text, timeout_ms)

    def _run_action(self, serial: str, busy: str, func, done):
        """Runs a phone command in the background. `done` is a message or a callable taking the result."""
        name = self._name(serial)
        self._notify(serial, busy, 0)

        def ok(result):
            self._notify(serial, done(result) if callable(done) else done)

        def failed(err):
            if serial in self._toasts:
                self._toasts[serial].hide()
            self._show_error(name, err)

        self.tasks.run(func, ok, failed)

    def _show_error(self, title: str, err: str):
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, title, err, QtWidgets.QMessageBox.Ok, self)
        box.setTextFormat(QtCore.Qt.PlainText)
        box.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        box.open()

    def show_task_panel(self, serial: str) -> Optional[TaskPanel]:
        """Shows the apps open on this phone, to switch between or close them."""
        card = self.cards.get(serial)
        if not card:
            return None
        self.activateWindow()  # so a click elsewhere closes the panel
        name = self._name(serial)
        actions = self._actions(serial)
        names = {a.package: a.name for a in self._apps.get(serial, [])}
        panel = TaskPanel(actions, names, lambda err: self._show_error(name, err), self)
        if not names:  # show package names first, readable names follow about 2s later
            def got(apps):
                self._apps[serial] = apps
                if shiboken6.isValid(panel):
                    panel.set_names({a.package: a.name for a in apps})
            self.tasks.run(lambda: self.scrcpy_manager.list_apps(serial, actions.adb_port), got,
                           lambda err: print(f"[MainWindow] App list failed for {serial}: {err}"))
        anchor = card if card.isVisible() else self.centralWidget()
        panel.move(anchor.mapToGlobal(QtCore.QPoint(max(0, (anchor.width() - panel.width()) // 2), 60)))
        panel.show()
        return panel

    def show_phone_menu(self, serial: str):
        if serial not in self.cards or self._popup_open():
            return
        self.activateWindow()  # so a click elsewhere closes the menu
        menu = self.build_phone_menu(serial)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(QtGui.QCursor.pos())

    def build_phone_menu(self, serial: str) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)

        def add(icon_name, text, func):
            # Deferred, so dialogs open after the menu has fully closed
            action = menu.addAction(theme.icon(icon_name), text)
            action.triggered.connect(
                lambda: QtCore.QTimer.singleShot(0, lambda: serial in self.cards and func(serial)))
            return action

        zoomed = serial == self.zoomed_serial
        locked = self.is_view_only(serial)
        add("shrink" if zoomed else "enlarge", "Thu nhỏ màn hình" if zoomed else "Mở màn hình lớn", self.toggle_zoom)
        shown = self.is_view_on(serial)
        add("emulator", "Tắt màn hình" if shown else "Hiển thị màn hình", lambda s: self.set_view_on(s, not shown))
        add("eye", "Cho thao tác từ PC" if locked else "Chỉ xem", lambda s: self.set_view_only([s], not locked))
        menu.addSeparator()
        changes_phone = [add("tasks", "Đa nhiệm…", self.show_task_panel)]
        recent = menu.addMenu(theme.icon("recent"), "Ứng dụng gần nhất")
        changes_phone.append(recent.menuAction())
        if not locked:
            self._load_app_menu(serial, recent)
        changes_phone.append(add("apk", "Cài đặt APK…", self.install_apks))
        changes_phone.append(add("import", "Nhập tệp…", self.import_files))
        add("export", "Xuất tệp…", self.export_files)
        menu.addSeparator()
        add("edit", "Đổi tên…", self._on_card_rename_requested)
        changes_phone.append(add("settings", "Mở cài đặt", self.open_phone_settings))
        changes_phone.append(add("restart", "Khởi động lại…", self.reboot_phone))
        for action in changes_phone:
            action.setEnabled(not locked)
        return menu

    def _load_app_menu(self, serial: str, menu: QtWidgets.QMenu):
        """Fills the app submenu in the background: 5 last used apps, then every user-installed app."""
        menu.addAction("Đang tải…").setEnabled(False)
        actions = self._actions(serial)
        cached = self._apps.get(serial)
        port = actions.adb_port

        def load():
            apps = cached or self.scrcpy_manager.list_apps(serial, port)
            return apps, actions.recent_packages()

        def show(result):
            apps, recent = result
            self._apps[serial] = apps
            if shiboken6.isValid(menu):
                self._fill_app_menu(serial, menu, apps, recent)

        def failed(err):
            if shiboken6.isValid(menu):
                menu.clear()
                menu.addAction("Không đọc được danh sách ứng dụng").setEnabled(False)
            print(f"[MainWindow] App list failed for {serial}: {err}")

        self.tasks.run(load, show, failed)

    def _fill_app_menu(self, serial: str, menu: QtWidgets.QMenu, apps: list, recent: List[str]):
        def add(target, app):
            target.addAction(app.name.replace("&", "&&")).triggered.connect(
                lambda: self._run_action(serial, f"Đang mở {app.name}…",
                                         lambda: self._actions(serial).launch_app(app.package), f"Đã mở {app.name}"))

        menu.clear()
        by_package = {a.package: a for a in apps}
        for app in [by_package[p] for p in recent if p in by_package][:5]:
            add(menu, app)
        menu.addSeparator()
        more = menu.addMenu("Xem thêm")
        for app in sorted((a for a in apps if not a.is_system), key=lambda a: a.name.casefold()):
            add(more, app)
        more.setEnabled(not more.isEmpty())

    def is_view_on(self, serial: str) -> bool:
        return self.is_viewing and serial not in self.paused_serials

    def set_view_on(self, serial: str, on: bool):
        """Stops or resumes drawing this phone on the PC. The phone's own screen is not touched."""
        if serial not in self.cards or on == self.is_view_on(serial):
            return
        if on:
            self.paused_serials.discard(serial)
            if self.is_viewing:
                self._begin_launch(serial, 0)
            else:  # everything was stopped: bring back this phone only
                self.paused_serials = set(self.cards) - {serial}
                self.start_all_views()
                for s in self.paused_serials:
                    self._show_paused(s)
        else:
            self.paused_serials.add(serial)
            self._launch_gen[serial] = self._launch_gen.get(serial, 0) + 1
            self._launching_serials.discard(serial)
            self.mouse_capture.remove_device_geometry(serial)
            if self.last_active_serial == serial:
                self.last_active_serial = None
            self.scrcpy_manager.stop_mirror(serial)
            self._show_paused(serial)

    def _show_paused(self, serial: str):
        self.cards[serial].clear_embed()
        self.cards[serial].update_status("Đã tắt hiển thị\nChuột phải để bật lại", theme.MUTED)

    def open_phone_settings(self, serial: str):
        self._run_action(serial, "Đang mở cài đặt…", self._actions(serial).open_settings, "Đã mở cài đặt")

    def reboot_phone(self, serial: str):
        text = f"Khởi động lại {self._name(serial)}?\nỨng dụng đang chạy trên phone sẽ bị đóng."
        if self.cards[serial].device.connection_type == "wifi":
            text += "\n\nPhone này nối qua Wi-Fi: sau khi khởi động lại có thể phải kết nối ADB lại từ đầu."
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "Khởi động lại phone", text, parent=self)
        box.setTextFormat(QtCore.Qt.PlainText)
        yes = box.addButton("Khởi động lại", QtWidgets.QMessageBox.AcceptRole)
        no = box.addButton("Hủy", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        box.exec()
        if box.clickedButton() is yes:
            self._run_action(serial, "Đang gửi lệnh khởi động lại…", self._actions(serial).reboot,
                             "Phone đang khởi động lại")

    def _run_files(self, serial: str, verb: str, paths: List[str], func, finish=None):
        """Runs func(path) for each file; one failure does not stop the others."""
        def work():
            errors = []
            for p in paths:
                try:
                    func(p)
                except Exception as e:
                    errors.append(f"{os.path.basename(p.rstrip('/'))}: {e}")
            if finish and len(errors) < len(paths):
                finish()
            if errors:
                raise RuntimeError(f"{verb} xong {len(paths) - len(errors)}/{len(paths)}. Lỗi:\n" + "\n".join(errors))
        self._run_action(serial, f"Đang {verb.lower()} {len(paths)} mục…", work, f"{verb} xong {len(paths)} mục")

    def install_apks(self, serial: str):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, f"Cài APK lên {self._name(serial)}", "", "Ứng dụng Android (*.apk)")
        if paths:
            self._run_files(serial, "Cài đặt", paths, self._actions(serial).install_apk,
                            finish=lambda: self._apps.pop(serial, None))

    def import_files(self, serial: str):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, f"Nhập tệp vào {self._name(serial)} (thư mục Download)")
        if paths:
            actions = self._actions(serial)
            self._run_files(serial, "Nhập", paths, actions.import_file, finish=actions.refresh_media)

    def export_files(self, serial: str):
        actions = self._actions(serial)
        dlg = PhoneFileDialog(actions, self._name(serial), self)
        accepted = dlg.exec() == QtWidgets.QDialog.Accepted
        paths = dlg.selected_paths()
        dlg.deleteLater()
        if not accepted or not paths:
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu trên máy tính")
        if folder:
            self._run_files(serial, "Xuất", paths, lambda p: actions.export_file(p, folder))

    def _on_pc_key_event(self, action_type: str, value):
        """Received from PCKeyboardCapture when TouchFleet is foreground."""
        origin = self.last_active_serial or self.master_serial
        if not origin or self._popup_open():
            return
        if self.is_view_only(origin):
            self._remind_view_only(origin)
            return
        if action_type == "text":
            self.dispatcher.dispatch_text(origin, str(value), source="PC Keyboard")
        elif action_type == "keyevent":
            self.dispatcher.dispatch_keyevent(origin, int(value), source="PC Keyboard")
        elif action_type == "keycombo" and isinstance(value, (tuple, list)) and len(value) == 2:
            self.dispatcher.dispatch_keycombination(origin, int(value[0]), int(value[1]), source="PC Keyboard")

    def _on_pc_gesture(self, *args, **kwargs):
        """Received from PCMouseCapture with originating device serial."""
        if len(args) >= 6:
            origin_serial = args[0]
            gesture = args[1]
            sx, sy, ex, ey = args[2], args[3], args[4], args[5]
            dur_ms = args[6] if len(args) > 6 else 100
        else:
            origin_serial = self.master_serial
            gesture = args[0]
            sx, sy, ex, ey = args[1], args[2], args[3], args[4]
            dur_ms = args[5] if len(args) > 5 else 100

        if origin_serial:
            self.last_active_serial = origin_serial  # also when locked: typing must not go to the previous phone
        if self.is_view_only(origin_serial):
            self._remind_view_only(origin_serial)
            return

        if gesture == "tap":
            self.dispatcher.dispatch_tap(origin_serial, sx, sy, source="PC Mouse")
        elif gesture == "longpress":
            self.dispatcher.dispatch_long_press(origin_serial, sx, sy, int(dur_ms), source="PC Mouse")
        elif gesture == "swipe":
            self.dispatcher.dispatch_swipe(origin_serial, sx, sy, ex, ey, int(dur_ms), source="PC Mouse")

    def _on_physical_touch(self, ev: TouchEvent):
        """Received from PhysicalTouchCapture on Master."""
        if not self.master_serial:
            return
        # Reject stale events if stamped with a different origin serial
        if hasattr(ev, "serial") and ev.serial and ev.serial != self.master_serial:
            return
        if ev.action == "UP":
            if ev.gesture == "tap":
                self.dispatcher.dispatch_tap(self.master_serial, ev.end_norm_x, ev.end_norm_y, source="Physical Touch")
            elif ev.gesture == "longpress":
                self.dispatcher.dispatch_long_press(self.master_serial, ev.end_norm_x, ev.end_norm_y, int(ev.duration_ms), source="Physical Touch")
            elif ev.gesture == "swipe":
                self.dispatcher.dispatch_swipe(self.master_serial, ev.start_norm_x, ev.start_norm_y, ev.end_norm_x, ev.end_norm_y, int(ev.duration_ms), source="Physical Touch")

    def _on_card_rename_requested(self, serial: str):
        """Prompts the user to set or clear a custom display name for a device."""
        dev = self.device_manager.devices.get(serial)
        if not dev:
            return
        current = dev.custom_name or dev.model
        dlg = QtWidgets.QInputDialog(self)
        dlg.setWindowTitle("Đổi tên thiết bị")
        dlg.setLabelText(f"Tên hiển thị cho {dev.model} ({serial}):\n(Để trống để quay về tên mặc định)")
        dlg.setTextValue(current)
        if dlg.exec() == QtWidgets.QDialog.Accepted:
            new_name = dlg.textValue()
            # If user left it identical to raw model and had no custom name, keep default
            if not dev.custom_name and new_name.strip() == dev.model:
                return
            self.rename_device(serial, new_name)

    def rename_device(self, serial: str, new_name: str):
        """Updates and persists a device's custom name, refreshing its card and status bar."""
        self.device_manager.set_custom_name(serial, new_name)
        card = self.cards.get(serial)
        if card:
            card.device.custom_name = self.device_manager.get_custom_name(serial)
            card.update_title()
        self._update_status_bar()

    def _update_status_bar(self):
        m_dev = self.device_manager.devices.get(self.master_serial) if self.master_serial else None
        m_name = (self.master_serial[:4] + "..." + self.master_serial[-4:]) if (self.master_serial and len(self.master_serial) > 8) else (self.master_serial or "None")
        m_model = m_dev.display_name if m_dev else "Unknown"

        slaves = sorted(list(self.dispatcher.slave_serials))
        s_count = len(slaves)
        s_names = []
        for s in slaves:
            s_dev = self.device_manager.devices.get(s)
            if s_dev and s_dev.custom_name.strip():
                s_names.append(s_dev.custom_name.strip())
            else:
                s_names.append(s[:4] + ".." + s[-3:] if len(s) > 7 else s)
        slaves_str = f"[{', '.join(s_names)}]" if s_names else "[]"
        input_mode = self.dispatcher.input_mode

        if not self.master_serial:
            sync_state, btn_text, prop = "ERROR", "SYNC: ERROR", "error"
        elif not self.dispatcher.sync_enabled:
            sync_state, btn_text, prop = "OFF", "SYNC: OFF", "off"
        elif s_count == 0:
            sync_state, btn_text, prop = "READY (Chưa chọn Slave)", "SYNC: READY (0)", "ready"
        else:
            sync_state, btn_text, prop = "ACTIVE", f"SYNC: ACTIVE ({s_count})", "active"
        self.btn_sync.setText(btn_text)
        theme.set_prop(self.btn_sync, "sync", prop)

        info = f"MASTER: {m_model} ({m_name}) | SLAVES: {s_count} {slaves_str} | SYNC: {sync_state}"
        self.lbl_info.setText(info)
        self.lbl_info.setToolTip(info)

        # One hint line, only when there is something the user should know
        guide = ""
        if self.dispatcher.sync_enabled and s_count == 0:
            guide = "Hãy chọn ít nhất một Slave (nút Slave cạnh tên phone) để bắt đầu đồng bộ"
        elif s_count and m_dev and not m_dev.touch_device_node and self.dispatcher.input_mode != "PC Mouse":
            guide = f"Master {m_model} không đọc được cảm ứng tay, chỉ đồng bộ bằng chuột PC"
        had_guide = not self.lbl_guide.isHidden()
        self.lbl_guide.setText(guide)
        self.lbl_guide.setToolTip(guide)
        self.lbl_guide.setVisible(bool(guide))
        self.toolbar.invalidate()
        if had_guide != bool(guide):
            self._autofit_window()
        else:
            self._relayout()  # the SYNC button width can change how the toolbar wraps

    def closeEvent(self, event):
        if hasattr(self, 'scan_timer'):
            self.scan_timer.stop()
        self.geom_timer.stop()
        self.health_timer.stop()
        self.is_viewing = False
        self.tasks.closed = True
        self.mouse_capture.clear_geometries()
        self.mouse_capture.stop()
        self.keyboard_capture.stop()
        self.touch_capture.stop_capture()
        self.pinch_manager.stop_all()
        if self.wifi:
            self.wifi.stop()
        self.scrcpy_manager.stop_all()
        self.dispatcher.stop_all()
        super().closeEvent(event)
