# src/core/scrcpy_manager.py
import os
import re
import sys
import time
import socket
import subprocess
import ctypes
from ctypes import wintypes
from typing import Dict, List, NamedTuple, Optional

user32 = ctypes.windll.user32

WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = ctypes.c_void_p
user32.EnumWindows.argtypes = [WNDENUMPROC, ctypes.c_void_p]
user32.EnumWindows.restype = ctypes.c_bool
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetClientRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.restype = ctypes.c_bool
user32.GetParent.argtypes = [ctypes.c_void_p]
user32.GetParent.restype = ctypes.c_void_p
user32.IsWindow.argtypes = [ctypes.c_void_p]
user32.IsWindow.restype = ctypes.c_bool
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.IsWindowVisible.restype = ctypes.c_bool
user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = ctypes.c_bool
user32.SetParent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.SetParent.restype = ctypes.c_void_p
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetWindowPos.restype = ctypes.c_bool
user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.ShowWindow.restype = ctypes.c_bool
user32.UpdateWindow.argtypes = [ctypes.c_void_p]
user32.UpdateWindow.restype = ctypes.c_bool
user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
user32.GetAncestor.restype = ctypes.c_void_p

# 64-bit safe GetWindowLongPtrW and SetWindowLongPtrW
user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
WS_BORDER = 0x00800000
WS_DLGFRAME = 0x00400000
WS_VISIBLE = 0x10000000
WS_CLIPSIBLINGS = 0x04000000
WS_CLIPCHILDREN = 0x02000000
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020
HWND_TOP = 0
SW_SHOWNA = 8  # show without taking the focus from the program in use

# scrcpy only shows its window once the first video frame has been rendered. Reparenting it before
# that point crashes scrcpy (0xC0000094), so we wait for it to be visible for this long first.
VISIBLE_SETTLE_SEC = 0.3
FIRST_FRAME_TIMEOUT_SEC = 20.0
WAKE_NUDGE_INTERVAL_SEC = 4.0

class AppInfo(NamedTuple):
    name: str
    package: str
    is_system: bool

def parse_app_list(text: str) -> List[AppInfo]:
    """Parses `scrcpy --list-apps`: ' * Name   package' (system) or ' - Name   package' (user installed)."""
    rows = re.findall(r"^ ([*-]) (.+?)\s+([A-Za-z]\w*(?:\.\w+)+)[ \t\r]*$", text, re.M)
    return [AppInfo(name.strip(), pkg, mark == "*") for mark, name, pkg in rows]

class ScrcpyInstance:
    def __init__(self, serial: str, process: subprocess.Popen, title: str, port: int, container_id: int, log_path: str = "", adb_port: int = 5037):
        self.serial = serial
        self.process = process
        self.title = title
        self.port = port
        self.container_id = container_id
        self.log_path = log_path
        self.adb_port = adb_port
        self.hwnd: Optional[int] = None
        self.error_msg: str = ""
        self.start_time: float = time.time()
        self.last_nudge: float = self.start_time
        self.visible_since: Optional[float] = None

class ScrcpyManager:
    """Manages scrcpy client processes and embeds their windows into Qt widgets."""
    def __init__(self, scrcpy_path: str, adb_path: str):
        self.scrcpy_path = os.path.abspath(scrcpy_path)
        self.adb_path = os.path.abspath(adb_path)
        self.instances: Dict[str, ScrcpyInstance] = {}
        self._log_files: Dict[str, any] = {}
        self._next_port = 27184

    def _allocate_free_port(self) -> int:
        """Finds an available local TCP port for scrcpy to avoid port collisions."""
        used = {inst.port for inst in self.instances.values()}
        for _ in range(50):
            candidate = self._next_port
            self._next_port += 2
            if self._next_port > 27280:
                self._next_port = 27184
            if candidate in used:
                continue
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
        return self._next_port

    def is_alive(self, serial: str) -> bool:
        """Returns True if scrcpy process for serial exists and is still running."""
        inst = self.instances.get(serial)
        if not inst or not inst.process:
            return False
        return inst.process.poll() is None

    def _environment(self, adb_port: int) -> dict:
        scrcpy_dir = os.path.dirname(self.scrcpy_path)
        env = dict(os.environ)
        env["ADB"] = self.adb_path
        env["ANDROID_ADB_SERVER_PORT"] = str(adb_port)
        env["SCRCPY_SERVER_PATH"] = os.path.join(scrcpy_dir, "scrcpy-server")
        env["PATH"] = f"{os.path.dirname(self.adb_path)};{scrcpy_dir};" + env.get("PATH", "")
        # SDL would make each new video window the active one, taking the focus from the program in use
        env["SDL_WINDOW_ACTIVATE_WHEN_SHOWN"] = "0"
        return env

    def list_apps(self, serial: str, adb_port: int = 5037) -> List[AppInfo]:
        """Apps that can be opened, with their display names (adb alone only knows package names). Blocks ~2s."""
        out = ""
        for _ in range(2):  # may fail once if another scrcpy is starting on the same phone
            res = subprocess.run(
                [self.scrcpy_path, "-s", serial, "--list-apps"], env=self._environment(adb_port),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", timeout=40,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            out = res.stdout
            apps = parse_app_list(out)
            if apps:
                return apps
        raise RuntimeError(out.strip()[-300:] or "scrcpy không trả về danh sách ứng dụng")

    def _wake_screen(self, serial: str, adb_port: int):
        """Sends KEYCODE_WAKEUP asynchronously (never blocks the GUI thread)."""
        try:
            subprocess.Popen(
                [self.adb_path, "-P", str(adb_port), "-s", serial, "shell", "input", "keyevent", "224"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
        except Exception:
            pass

    def start_mirror(self, serial: str, container_win_id: int, max_size: int = 720, max_fps: int = 30, video_bit_rate: str = "2M", adb_port: int = 5037) -> bool:
        """Launches scrcpy in lightweight optimized mode (720p, 2Mbps) to keep phones cool and PC smooth."""
        if serial in self.instances:
            self.stop_mirror(serial)

        title = f"scrcpy_embed_{serial}"
        port = self._allocate_free_port()

        # Wake up screen if asleep so the video stream is not black
        self._wake_screen(serial, adb_port)

        scrcpy_dir = os.path.dirname(self.scrcpy_path)
        env = self._environment(adb_port)

        import tempfile
        log_dir = os.path.join(tempfile.gettempdir(), "TouchFleet", "logs")
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, f"scrcpy_{re.sub(r'[^A-Za-z0-9._-]', '_', serial)}.log")

        cmd = [
            self.scrcpy_path,
            "-s", serial,
            f"--window-title={title}",
            f"--port={port}",
            "--window-x=-32000",
            "--window-y=-32000",
            "--window-borderless",
            "--no-window-aspect-ratio-lock",
            "--no-audio",
            "--no-control",
            f"--max-size={max_size}",
            f"--max-fps={max_fps}",
            f"--video-bit-rate={video_bit_rate}"
        ]

        try:
            log_f = open(log_path, "w", encoding="utf-8", errors="replace")
            self._log_files[serial] = log_f
            proc = subprocess.Popen(
                cmd,
                env=env,
                cwd=scrcpy_dir,
                stdout=log_f,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                close_fds=True
            )
            inst = ScrcpyInstance(serial, proc, title, port, container_win_id, log_path, adb_port=adb_port)
            self.instances[serial] = inst
            print(f"[ScrcpyManager] Started scrcpy for {serial} (PID: {proc.pid}, port: {port}, adb_port: {adb_port}, title: {title})")
            return True
        except Exception as e:
            print(f"[ScrcpyManager] Failed to launch scrcpy for {serial}: {e}")
            return False

    def check_and_embed(self, serial: str) -> str:
        """
        Polls for window and embeds if ready.
        Returns: 'EMBEDDED', 'WAITING', or 'FAILED'.
        """
        if serial not in self.instances:
            return "FAILED"

        inst = self.instances[serial]
        if inst.hwnd and user32.IsWindow(inst.hwnd):
            return "EMBEDDED"

        # Check process liveness
        ret = inst.process.poll()
        if ret is not None:
            # Process terminated prematurely!
            err_text = ""
            if inst.log_path and os.path.exists(inst.log_path):
                try:
                    with open(inst.log_path, "r", encoding="utf-8", errors="replace") as f:
                        lines = f.readlines()
                        err_text = "".join(lines[-10:]).strip()
                except Exception:
                    pass
            if not err_text:
                try:
                    out, err = inst.process.communicate(timeout=0.1)
                    err_text = (err or out or "").strip()
                except Exception:
                    pass
            inst.error_msg = f"Process exited with code {ret}: {err_text}"
            print(f"[ScrcpyManager] {inst.error_msg}")
            return "FAILED"

        now = time.time()
        elapsed = now - inst.start_time
        hwnd = self._find_hwnd(inst)

        if hwnd:
            if inst.visible_since is None:
                inst.visible_since = now
            if now - inst.visible_since < VISIBLE_SETTLE_SEC:
                return "WAITING"
            inst.hwnd = hwnd
            self._attach(inst)
            print(f"[ScrcpyManager] Successfully embedded video HWND 0x{hwnd:x} for {serial}")
            return "EMBEDDED"

        # No first frame yet: the phone is probably asleep, nudge it now and then
        if now - inst.last_nudge > WAKE_NUDGE_INTERVAL_SEC:
            inst.last_nudge = now
            self._wake_screen(serial, inst.adb_port)

        if elapsed > FIRST_FRAME_TIMEOUT_SEC:
            inst.error_msg = f"Timed out waiting for first video frame ({inst.title})"
            print(f"[ScrcpyManager] {inst.error_msg}")
            return "FAILED"

        return "WAITING"

    def _attach(self, inst: ScrcpyInstance):
        """Reparents the scrcpy window into its Qt container as a borderless child."""
        hwnd = inst.hwnd
        if not (inst.container_id and user32.IsWindow(inst.container_id)):
            return

        # Strip all top-level window borders, caption, minimize/maximize/close buttons
        mask = (WS_POPUP | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU | WS_BORDER | WS_DLGFRAME)
        raw_style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        new_style = (raw_style & (~mask & 0xFFFFFFFF)) | WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS | WS_CLIPCHILDREN
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, new_style if new_style < 0x80000000 else new_style - 0x100000000)

        # Only after WS_CHILD is set: docking a top-level window makes it the active one. The user's typing
        # in another program would then go to the phone, and clicks would not bring TouchFleet to the front.
        user32.SetParent(hwnd, inst.container_id)

        # Strip extended dialog / window edge styles
        raw_ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        new_ex = raw_ex & (~(0x0001 | 0x0100 | 0x0200 | 0x20000) & 0xFFFFFFFF)
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_ex if new_ex < 0x80000000 else new_ex - 0x100000000)

        # force=True so SWP_FRAMECHANGED always applies
        self.resize_window(inst.serial, force=True)
        user32.ShowWindow(hwnd, SW_SHOWNA)
        user32.UpdateWindow(hwnd)

    def verify_embed(self, serial: str, container_id: int) -> str:
        """
        Checks that an embedded view is really on screen and repairs its placement if not.
        Returns 'OK', 'REPAIRED', or 'DEAD' (the mirror must be relaunched).
        """
        inst = self.instances.get(serial)
        if not inst or not self.is_alive(serial) or not inst.hwnd or not user32.IsWindow(inst.hwnd):
            return "DEAD"
        style = user32.GetWindowLongPtrW(inst.hwnd, GWL_STYLE)
        if user32.GetParent(inst.hwnd) != container_id or not (style & WS_VISIBLE):
            inst.container_id = container_id
            self._attach(inst)
            return "REPAIRED"
        self.resize_window(serial)  # no-op unless position or size is wrong
        return "OK"

    def _find_hwnd(self, inst: ScrcpyInstance) -> Optional[int]:
        """
        Finds the visible SDL_app video window owned by this instance's process.
        Matching by PID (not title) avoids grabbing the window of a leftover scrcpy from an earlier run.
        """
        target_pid = inst.process.pid
        found: List[int] = []

        def _cb(h, lp):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == target_pid and user32.IsWindowVisible(h):
                c_buf = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(h, c_buf, 256)
                if c_buf.value == "SDL_app":
                    rect = wintypes.RECT()
                    user32.GetWindowRect(h, ctypes.byref(rect))
                    if rect.right - rect.left > 50 and rect.bottom - rect.top > 50:
                        found.append(h)
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return found[0] if found else None

    def resize_window(self, serial: str, x: int = 0, y: int = 0, width: int = 0, height: int = 0, force: bool = False):
        """Resizes the embedded child video window to fill its container."""
        if serial in self.instances and self.instances[serial].hwnd:
            inst = self.instances[serial]
            hwnd = inst.hwnd
            if user32.IsWindow(hwnd):
                cw = width
                ch = height
                if (cw <= 0 or ch <= 0) and inst.container_id and user32.IsWindow(inst.container_id):
                    c_rect = wintypes.RECT()
                    if user32.GetClientRect(inst.container_id, ctypes.byref(c_rect)):
                        cw = c_rect.right - c_rect.left
                        ch = c_rect.bottom - c_rect.top
                safe_w = max(32, cw)
                safe_h = max(32, ch)

                # Avoid spamming SetWindowPos if already at exact position and size
                if not force:
                    cur, box = wintypes.RECT(), wintypes.RECT()
                    if (user32.GetWindowRect(hwnd, ctypes.byref(cur))
                            and user32.GetWindowRect(inst.container_id, ctypes.byref(box))
                            and (cur.left, cur.top) == (box.left, box.top)
                            and (cur.right - cur.left, cur.bottom - cur.top) == (safe_w, safe_h)):
                        return

                user32.SetWindowPos(
                    hwnd,
                    HWND_TOP,
                    0, 0, safe_w, safe_h,
                    SWP_SHOWWINDOW | SWP_NOACTIVATE | SWP_FRAMECHANGED
                )

    def set_window_visible(self, serial: str, visible: bool):
        """Hides or shows the docked window (e.g. on minimize/restore)."""
        if serial in self.instances and self.instances[serial].hwnd:
            hwnd = self.instances[serial].hwnd
            if user32.IsWindow(hwnd):
                user32.ShowWindow(hwnd, SW_SHOWNA if visible else 0)

    def get_error(self, serial: str) -> str:
        inst = self.instances.get(serial)
        return inst.error_msg if inst else ""

    def stop_mirror(self, serial: str):
        """Terminates scrcpy process for a given serial."""
        if serial in self.instances:
            inst = self.instances.pop(serial)
            if inst.hwnd and user32.IsWindow(inst.hwnd):
                user32.ShowWindow(inst.hwnd, 0)
            if inst.process:
                try:
                    inst.process.terminate()
                    inst.process.wait(timeout=0.5)
                except Exception:
                    inst.process.kill()

        if serial in self._log_files:
            try:
                self._log_files[serial].close()
            except Exception:
                pass
            del self._log_files[serial]

    def stop_all(self):
        """Stops all running scrcpy mirrors."""
        for s in list(self.instances.keys()):
            self.stop_mirror(s)
