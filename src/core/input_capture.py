# src/core/input_capture.py
import sys
import time
import threading
import subprocess
import ctypes
from ctypes import wintypes
from typing import Optional, Callable, Tuple, Dict
from src.core.gesture_normalizer import GestureNormalizer
from src.core.touch_decoder import TouchDecoder, TouchEvent

user32 = ctypes.windll.user32

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
GA_ROOT = 2

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = ctypes.c_void_p
user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
user32.GetAncestor.restype = ctypes.c_void_p
user32.IsIconic.argtypes = [ctypes.c_void_p]
user32.IsIconic.restype = ctypes.c_bool
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.IsWindowVisible.restype = ctypes.c_bool
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short
user32.ToUnicode.argtypes = [
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ubyte),
    wintypes.LPWSTR, ctypes.c_int, wintypes.UINT
]
user32.ToUnicode.restype = ctypes.c_int

class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong)
    ]

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong)
    ]

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, ctypes.c_int, wintypes.WPARAM, ctypes.POINTER(MSLLHOOKSTRUCT))
KBDHOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, ctypes.c_int, wintypes.WPARAM, ctypes.POINTER(KBDLLHOOKSTRUCT))

class PCMouseCapture:
    """Hooks Windows mouse events globally and intercepts clicks on phone window containers."""
    def __init__(self, on_gesture: Callable):
        self.on_gesture = on_gesture  # func(origin_serial, gesture_type, start_nx, start_ny, end_nx, end_ny, duration_ms)
        self.hook: Optional[int] = None
        self.c_proc = None
        self.on_context: Optional[Callable] = None  # func(serial): right click on a phone
        self.is_blocked: Optional[Callable] = None  # func() -> bool: a menu or dialog is open
        self.on_press: Optional[Callable] = None  # func(): button pressed on TouchFleet's window
        self._context_serial: Optional[str] = None

        # Dict mapping serial -> (screen_x, screen_y, w, h, dev_w, dev_h)
        self.device_geometries: Dict[str, Tuple[int, int, int, int, int, int]] = {}
        self.root_hwnd: Optional[int] = None
        self.valid_hwnds: set = set()

        self.is_tracking = False
        self.tracking_serial: Optional[str] = None
        self.tracking_rect: Optional[Tuple[int, int, int, int]] = None
        self.tracking_dev_size: Optional[Tuple[int, int]] = None
        self.down_time = 0.0
        self.start_norm: Optional[Tuple[float, float]] = None
        self.last_norm: Optional[Tuple[float, float]] = None

    def set_root_hwnd(self, hwnd: Optional[int]):
        self.root_hwnd = int(hwnd) if hwnd else None

    def update_valid_hwnds(self, hwnds):
        self.valid_hwnds = {int(h) for h in hwnds if h}

    def clear_geometries(self):
        """Clears all monitored screen regions and cancels active tracking."""
        self.device_geometries.clear()
        self.cancel_tracking()

    def update_device_geometry(self, serial: str, screen_x: int, screen_y: int, w: int, h: int, dev_w: int, dev_h: int):
        self.device_geometries[serial] = (screen_x, screen_y, w, h, dev_w, dev_h)

    def remove_device_geometry(self, serial: str):
        self.device_geometries.pop(serial, None)
        if self.tracking_serial == serial:
            self.cancel_tracking()

    def _serial_at(self, x: int, y: int) -> Optional[str]:
        for serial, (rx, ry, rw, rh, _, _) in list(self.device_geometries.items()):
            if rx <= x < rx + rw and ry <= y < ry + rh:
                return serial
        return None

    def cancel_tracking(self):
        """Cancels any in-progress mouse drag/gesture immediately."""
        self.is_tracking = False
        self.tracking_serial = None
        self.tracking_rect = None
        self.tracking_dev_size = None
        self.start_norm = None
        self.last_norm = None

    def start(self):
        if self.hook:
            return

        def _mouse_proc(nCode, wParam, lParam):
            if nCode >= 0 and self.device_geometries:
                event = lParam.contents
                mx = event.pt.x
                my = event.pt.y

                # If root_hwnd is configured, ensure our application window is visible, not minimized,
                # and that the window under the cursor actually belongs to TouchFleet.
                if self.root_hwnd:
                    # 1. Do not capture if tool window is minimized or hidden
                    if user32.IsIconic(self.root_hwnd) or not user32.IsWindowVisible(self.root_hwnd):
                        if self.is_tracking:
                            self.cancel_tracking()
                        return user32.CallNextHookEx(None, nCode, wParam, lParam)

                    # 2. Topmost window check on button down:
                    # Determine the window directly under the cursor. If user clicked on another application
                    # (e.g. browser, file explorer, game, taskbar) covering our window, do NOT intercept!
                    if wParam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN):
                        hwnd_at_pt = user32.WindowFromPoint(event.pt)
                        if not hwnd_at_pt:
                            return user32.CallNextHookEx(None, nCode, wParam, lParam)

                        root_at_pt = user32.GetAncestor(hwnd_at_pt, GA_ROOT)
                        is_ours = (
                            hwnd_at_pt == self.root_hwnd
                            or root_at_pt == self.root_hwnd
                            or hwnd_at_pt in self.valid_hwnds
                            or root_at_pt in self.valid_hwnds
                        )
                        if not is_ours:
                            # Click was on another application in Windows
                            return user32.CallNextHookEx(None, nCode, wParam, lParam)

                # A click that closes a menu, or lands beside a dialog, must not reach the phone
                if wParam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN) and self.is_blocked and self.is_blocked():
                    return user32.CallNextHookEx(None, nCode, wParam, lParam)

                if wParam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN) and self.root_hwnd and self.on_press:
                    self.on_press()

                if wParam == WM_RBUTTONDOWN:
                    self._context_serial = self._serial_at(mx, my)
                elif wParam == WM_RBUTTONUP:
                    serial, self._context_serial = self._context_serial, None
                    if serial and self.on_context and self._serial_at(mx, my) == serial:
                        try:
                            self.on_context(serial)
                        except Exception as err:
                            print(f"[PCMouseCapture] Context menu error: {err}")

                if wParam == WM_LBUTTONDOWN:
                    # Identify which phone container was clicked
                    for serial, (rx, ry, rw, rh, dev_w, dev_h) in list(self.device_geometries.items()):
                        if (rx <= mx < rx + rw) and (ry <= my < ry + rh):
                            norm = GestureNormalizer.window_to_normalized(
                                mx - rx, my - ry, rw, rh, dev_w, dev_h
                            )
                            if norm:
                                self.is_tracking = True
                                self.tracking_serial = serial
                                self.tracking_rect = (rx, ry, rw, rh)
                                self.tracking_dev_size = (dev_w, dev_h)
                                self.down_time = time.time()
                                self.start_norm = norm
                                self.last_norm = norm
                                break

                elif wParam == WM_MOUSEMOVE:
                    if self.is_tracking and self.tracking_rect and self.tracking_dev_size:
                        rx, ry, rw, rh = self.tracking_rect
                        dev_w, dev_h = self.tracking_dev_size
                        norm = GestureNormalizer.window_to_normalized(
                            mx - rx, my - ry, rw, rh, dev_w, dev_h
                        )
                        if norm:
                            self.last_norm = norm

                elif wParam == WM_LBUTTONUP:
                    if self.is_tracking and self.tracking_serial:
                        origin_serial = self.tracking_serial
                        self.is_tracking = False
                        now = time.time()
                        dur_ms = (now - self.down_time) * 1000.0
                        end_norm = self.last_norm or self.start_norm
                        if self.start_norm and end_norm:
                            gesture = GestureNormalizer.classify_gesture(
                                self.start_norm[0], self.start_norm[1],
                                end_norm[0], end_norm[1],
                                dur_ms
                            )
                            start_nx, start_ny = self.start_norm[0], self.start_norm[1]
                            end_nx, end_ny = end_norm[0], end_norm[1]

                            # Dispatch gesture synchronously (non-blocking queue insertion <0.05ms)
                            try:
                                self.on_gesture(
                                    origin_serial,
                                    gesture,
                                    start_nx, start_ny,
                                    end_nx, end_ny,
                                    dur_ms
                                )
                            except TypeError:
                                try:
                                    self.on_gesture(
                                        gesture,
                                        start_nx, start_ny,
                                        end_nx, end_ny,
                                        dur_ms
                                    )
                                except Exception as err:
                                    print(f"[PCMouseCapture] Gesture dispatch error: {err}")
                            except Exception as err:
                                print(f"[PCMouseCapture] Gesture dispatch error: {err}")
                        self.cancel_tracking()

            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self.c_proc = HOOKPROC(_mouse_proc)
        self.hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self.c_proc, None, 0)

    def ensure_hook_alive(self):
        """Ensures the low-level mouse hook remains registered in the Windows hook chain."""
        if not self.hook:
            self.start()

    def stop(self):
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)
            self.hook = None
            self.c_proc = None
            self.is_tracking = False


class PCKeyboardCapture:
    """Hooks Windows keyboard events when TouchFleet is the active foreground window."""

    SPECIAL_KEY_MAP = {
        0x0D: 66,   # VK_RETURN -> KEYCODE_ENTER
        0x08: 67,   # VK_BACK -> KEYCODE_DEL
        0x09: 61,   # VK_TAB -> KEYCODE_TAB
        0x1B: 111,  # VK_ESCAPE -> KEYCODE_ESCAPE
        0x2E: 112,  # VK_DELETE -> KEYCODE_FORWARD_DEL
        0x20: 62,   # VK_SPACE -> KEYCODE_SPACE
        0x25: 21,   # VK_LEFT -> KEYCODE_DPAD_LEFT
        0x26: 19,   # VK_UP -> KEYCODE_DPAD_UP
        0x27: 22,   # VK_RIGHT -> KEYCODE_DPAD_RIGHT
        0x28: 20,   # VK_DOWN -> KEYCODE_DPAD_DOWN
        0x24: 122,  # VK_HOME -> KEYCODE_MOVE_HOME
        0x23: 123,  # VK_END -> KEYCODE_MOVE_END
    }

    CTRL_COMBO_MAP = {
        0x41: 29,   # Ctrl+A -> KEYCODE_A
        0x43: 31,   # Ctrl+C -> KEYCODE_C
        0x56: 50,   # Ctrl+V -> KEYCODE_V
        0x58: 52,   # Ctrl+X -> KEYCODE_X
        0x5A: 54,   # Ctrl+Z -> KEYCODE_Z
    }

    def __init__(self, on_key_event: Callable):
        """on_key_event(action_type, value): action_type in ('text', 'keyevent', 'keycombo')."""
        self.on_key_event = on_key_event
        self.hook: Optional[int] = None
        self.c_proc = None
        self.root_hwnd: Optional[int] = None
        self.valid_hwnds: set = set()

    def set_root_hwnd(self, hwnd: Optional[int]):
        self.root_hwnd = int(hwnd) if hwnd else None

    def update_valid_hwnds(self, hwnds):
        self.valid_hwnds = {int(h) for h in hwnds if h}

    def _is_app_foreground(self) -> bool:
        if not self.root_hwnd:
            return False
        if user32.IsIconic(self.root_hwnd) or not user32.IsWindowVisible(self.root_hwnd):
            return False
        fg = user32.GetForegroundWindow()
        if not fg:
            return False
        fg_root = user32.GetAncestor(fg, GA_ROOT)
        return (
            fg == self.root_hwnd
            or fg_root == self.root_hwnd
            or fg in self.valid_hwnds
            or fg_root in self.valid_hwnds
        )

    def _translate_vk(self, vk: int, scan: int) -> Optional[Tuple[str, object]]:
        # Never intercept when Alt or Win key is held (preserve Windows hotkeys)
        if (user32.GetAsyncKeyState(0x12) & 0x8000) or (user32.GetAsyncKeyState(0x5B) & 0x8000) or (user32.GetAsyncKeyState(0x5C) & 0x8000):
            return None

        # Handle Ctrl shortcuts (Ctrl+A/C/V/X/Z)
        ctrl_down = bool(user32.GetAsyncKeyState(0x11) & 0x8000)
        if ctrl_down:
            if vk in self.CTRL_COMBO_MAP:
                return ("keycombo", (113, self.CTRL_COMBO_MAP[vk]))
            return None

        if vk in self.SPECIAL_KEY_MAP:
            return ("keyevent", self.SPECIAL_KEY_MAP[vk])

        # Ignore pure modifier keys
        if vk in (0x10, 0x11, 0x12, 0x14, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5):
            return None

        # Translate printable ASCII using Windows keyboard state (Shift / CapsLock)
        key_state = (ctypes.c_ubyte * 256)()
        if user32.GetAsyncKeyState(0x10) & 0x8000:
            key_state[0x10] = 0x80
        if user32.GetKeyState(0x14) & 0x0001:
            key_state[0x14] = 0x01

        buf = ctypes.create_unicode_buffer(8)
        res = user32.ToUnicode(vk, scan, key_state, buf, 8, 0)
        if res == 1:
            ch = buf.value[0]
            if ch == "'":
                return ("keyevent", 75)  # KEYCODE_APOSTROPHE
            if 0x21 <= ord(ch) <= 0x7E:
                return ("text", ch)
        return None

    def start(self):
        if self.hook:
            return

        def _kb_proc(nCode, wParam, lParam):
            if nCode >= 0 and wParam == WM_KEYDOWN:
                try:
                    if self._is_app_foreground():
                        event = lParam.contents
                        translated = self._translate_vk(event.vkCode, event.scanCode)
                        if translated:
                            action_type, val = translated
                            self.on_key_event(action_type, val)
                except Exception as err:
                    print(f"[PCKeyboardCapture] Key dispatch error: {err}")
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        self.c_proc = KBDHOOKPROC(_kb_proc)
        self.hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self.c_proc, None, 0)

    def ensure_hook_alive(self):
        """Ensures the low-level keyboard hook remains registered."""
        if not self.hook:
            self.start()

    def stop(self):
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)
            self.hook = None
            self.c_proc = None


class PhysicalTouchCapture:
    """Reads real-time physical touch events from master phone via adb shell getevent -lt."""
    def __init__(self, adb_path: str, on_touch_event: Callable):
        self.adb_path = adb_path
        self.on_touch_event = on_touch_event  # func(TouchEvent)
        self.master_serial: Optional[str] = None
        self.decoder: Optional[TouchDecoder] = None
        self.current_port: int = 5037
        self.current_node: Optional[str] = None

        self.proc: Optional[subprocess.Popen] = None
        self.thread: Optional[threading.Thread] = None
        self.running = False
        self.last_start_time: float = 0.0

    def is_running(self) -> bool:
        """Returns True if the capture thread is alive."""
        return bool(self.running and self.thread is not None and self.thread.is_alive())

    def start_capture(self, master_serial: str, min_x: int, max_x: int, min_y: int, max_y: int, target_device_node: Optional[str] = None, adb_port: int = 5037):
        now = time.time()
        if self.is_running() and self.master_serial == master_serial and self.current_port == adb_port and self.current_node == target_device_node:
            return  # Already actively capturing on this device and port

        if self.is_running() and (now - self.last_start_time < 2.0):
            return  # Cooldown protection against rapid restart thrashing

        self.stop_capture()
        if not target_device_node:
            print(f"[PhysicalTouchCapture] Warning: Cannot start physical touch capture for {master_serial} (target_device_node is None)")
            return

        self.master_serial = master_serial
        self.current_port = adb_port
        self.current_node = target_device_node
        self.decoder = TouchDecoder(min_x, max_x, min_y, max_y, target_device_node=target_device_node)
        self.running = True
        self.last_start_time = now

        capture_thread = threading.Thread(target=self._capture_loop, args=(master_serial, adb_port), daemon=True)
        self.thread = capture_thread
        capture_thread.start()

    def _capture_loop(self, serial: str, adb_port: int = 5037):
        if not serial:
            return

        import tempfile
        target_node = self.decoder.target_device_node if self.decoder else None
        if target_node:
            cmd = [self.adb_path, "-P", str(adb_port), "-s", serial, "shell", "getevent", "-lt", target_node]
        else:
            cmd = [self.adb_path, "-P", str(adb_port), "-s", serial, "shell", "getevent", "-lt"]
        proc = None
        try:
            print(f"[PhysicalTouchCapture] Starting getevent stream on {serial} (target_node={target_node}, port={adb_port})...")
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                cwd=tempfile.gettempdir(),
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            self.proc = proc

            while self.running and self.master_serial == serial and proc.poll() is None:
                line = proc.stdout.readline()
                if not line:
                    break
                if not self.running or self.master_serial != serial:
                    break
                if self.decoder:
                    events = self.decoder.process_line(line)
                    for ev in events:
                        ev.serial = serial
                        if ev.action == "UP":
                            print(f"[PhysicalTouchCapture] Decoded {ev.gesture.upper()} at ({ev.norm_x:.3f}, {ev.norm_y:.3f}) dur={ev.duration_ms:.1f}ms on {serial}")
                        self.on_touch_event(ev)
        except Exception as e:
            if self.running and self.master_serial == serial:
                print(f"[PhysicalTouchCapture] getevent stream error on {serial}: {e}")
        finally:
            if proc:
                try:
                    proc.terminate()
                except Exception:
                    pass
            # Mark running = False if thread finished unexpectedly so watchdog can restart
            if self.master_serial == serial:
                self.running = False
            print(f"[PhysicalTouchCapture] Stopped getevent stream on {serial}")

    def stop_capture(self):
        self.running = False
        self.master_serial = None
        proc = self.proc
        self.proc = None
        if proc:
            try:
                proc.terminate()
            except Exception:
                pass
        self.thread = None
