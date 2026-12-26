# src/core/pinch.py
"""Two-finger pinch on a phone, for "zoom in/out".

`adb shell input` can only move one finger, so this talks to a second scrcpy-server that has control
only (no video, no audio). It is started on the first pinch and closed after a few idle minutes.
"""
import math
import os
import queue
import random
import re
import socket
import struct
import subprocess
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

REMOTE_JAR = "/data/local/tmp/touchfleet-server.jar"  # not scrcpy's own file: it deletes that one on exit
IDLE_CLOSE_SEC = 300
NEAR, FAR = 0.16, 0.23  # finger distance from the centre, as a share of the short screen side
STEPS = 12
STEP_SEC = 0.016
DOWN, UP, MOVE = 0, 1, 2

Point = Tuple[int, int]


def touch_message(action: int, pointer: int, point: Point, size: Tuple[int, int]) -> bytes:
    """scrcpy INJECT_TOUCH_EVENT: type, action, pointer id, x, y, screen w, h, pressure, action button, buttons."""
    return struct.pack(">BBqiiHHHii", 2, action, pointer, point[0], point[1], size[0], size[1],
                       0 if action == UP else 0xFFFF, 0, 0)


def pinch_path(w: int, h: int, zoom_in: bool) -> List[Tuple[Point, Point]]:
    """Positions of the two fingers, moving apart (or together) diagonally around the screen centre."""
    r0, r1 = (NEAR, FAR) if zoom_in else (FAR, NEAR)
    out = []
    for i in range(STEPS + 1):
        d = round((r0 + (r1 - r0) * i / STEPS) * min(w, h) * math.sqrt(0.5))
        out.append(((w // 2 - d, h // 2 + d), (w // 2 + d, h // 2 - d)))
    return out


def parse_screen_size(text: str) -> Optional[Tuple[int, int]]:
    """Current size from `dumpsys window displays`; follows the rotation, unlike `wm size`."""
    m = re.search(r"\bcur=(\d+)x(\d+)", text)
    return (int(m[1]), int(m[2])) if m else None


class PinchChannel:
    """One phone's control connection, used from its own thread so the window never waits for it."""

    def __init__(self, scrcpy_path: str, adb_path: str, serial: str, adb_port: int, on_error: Callable[[str, str], None]):
        self.scrcpy_path = scrcpy_path
        self.adb_path = adb_path
        self.serial = serial
        self.adb_port = adb_port
        self.on_error = on_error
        self.queue: queue.Queue = queue.Queue(maxsize=3)  # more clicks than that would keep zooming long after
        self.sock: Optional[socket.socket] = None
        self.server: Optional[subprocess.Popen] = None
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def pinch(self, zoom_in: bool):
        try:
            self.queue.put_nowait(zoom_in)
        except queue.Full:
            pass

    def stop(self):
        self.running = False
        try:
            self.queue.put_nowait(None)  # wake the thread, which closes the connection
        except queue.Full:
            pass

    def _loop(self):
        while self.running:
            try:
                zoom_in = self.queue.get(timeout=IDLE_CLOSE_SEC)
            except queue.Empty:
                self._close()
                continue
            if zoom_in is None or not self.running:
                break
            try:
                self._pinch(zoom_in)
            except Exception as e:
                self._close()
                print(f"[Pinch] {self.serial}: {e}")
                if self.running:
                    self.on_error(self.serial, str(e))
        self._close()

    def _pinch(self, zoom_in: bool):
        size = parse_screen_size(self._adb("shell", "dumpsys", "window", "displays"))
        if not size:
            raise RuntimeError("không đọc được kích thước màn hình")
        if self.sock and not self._alive():
            self._close()  # phone rebooted or Wi-Fi dropped since the last pinch
        if not self.sock:
            self._connect()
        path = pinch_path(size[0], size[1], zoom_in)
        both = lambda action, fingers: b"".join(touch_message(action, i, p, size) for i, p in enumerate(fingers))
        try:
            self.sock.sendall(both(DOWN, path[0]))
            for fingers in path[1:]:
                time.sleep(STEP_SEC)
                self.sock.sendall(both(MOVE, fingers))
            time.sleep(0.08)  # rest before lifting, so the content does not keep gliding
        finally:
            self.sock.sendall(both(UP, path[-1]))

    def _alive(self) -> bool:
        if self.server is None or self.server.poll() is not None:
            return False
        self.sock.setblocking(False)
        try:
            return self.sock.recv(1024) != b""
        except BlockingIOError:
            return True
        except OSError:
            return False
        finally:
            self.sock.settimeout(5)

    def _connect(self):
        self._adb("push", os.path.join(os.path.dirname(self.scrcpy_path), "scrcpy-server"), REMOTE_JAR)
        scid = f"{random.getrandbits(31):08x}"
        port = int(self._adb("forward", "tcp:0", f"localabstract:scrcpy_{scid}").strip())
        try:
            self.server = subprocess.Popen(
                self._adb_cmd("shell", f"CLASSPATH={REMOTE_JAR}", "app_process", "/", "com.genymobile.scrcpy.Server",
                              server_version(self.scrcpy_path), f"scid={scid}", "log_level=warn", "video=false",
                              "audio=false", "control=true", "tunnel_forward=true", "send_device_meta=false",
                              "clipboard_autosync=false", "cleanup=false", "power_on=false"),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
            deadline = time.time() + 10
            while self.running and time.time() < deadline and self.server.poll() is None:
                # adb accepts at once even if the server is not up yet; the first byte proves it is
                sock = socket.create_connection(("127.0.0.1", port), timeout=5)
                try:
                    if sock.recv(1) == b"\0":
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        self.sock = sock
                        return
                except OSError:
                    pass
                sock.close()
                time.sleep(0.1)
            raise RuntimeError("phone không mở được kênh điều khiển hai ngón")
        finally:
            try:
                self._adb("forward", "--remove", f"tcp:{port}")  # the open connection stays
            except Exception:
                pass

    def _close(self):
        """Closing the socket ends the server on the phone too."""
        if self.sock:
            self.sock.close()
            self.sock = None
        if self.server:
            try:
                self.server.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.server.terminate()
            self.server = None

    def _adb_cmd(self, *args) -> List[str]:
        return [self.adb_path, "-P", str(self.adb_port), "-s", self.serial, *args]

    def _adb(self, *args) -> str:
        res = subprocess.run(self._adb_cmd(*args), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=20, creationflags=_NO_WINDOW)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip()[-300:] or "lệnh adb thất bại")
        return res.stdout


_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_versions: Dict[str, str] = {}


def server_version(scrcpy_path: str) -> str:
    """The server refuses to start unless it is told its exact version."""
    if scrcpy_path not in _versions:
        out = subprocess.run([scrcpy_path, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=10, creationflags=_NO_WINDOW).stdout
        m = re.search(r"scrcpy (\S+)", out)
        if not m:
            raise RuntimeError("không đọc được phiên bản scrcpy")
        _versions[scrcpy_path] = m[1]
    return _versions[scrcpy_path]


class PinchManager:
    """Pinch channels of all phones, opened when first needed."""

    def __init__(self, scrcpy_path: str, adb_path: str, on_error: Callable[[str, str], None]):
        self.scrcpy_path = scrcpy_path
        self.adb_path = adb_path
        self.on_error = on_error
        self.channels: Dict[str, PinchChannel] = {}

    def pinch(self, serial: str, zoom_in: bool, adb_port: int = 5037):
        ch = self.channels.get(serial)
        if ch and ch.adb_port != adb_port:
            ch.stop()
            ch = None
        if not ch:
            ch = self.channels[serial] = PinchChannel(self.scrcpy_path, self.adb_path, serial, adb_port, self.on_error)
        ch.pinch(zoom_in)

    def stop(self, serial: str):
        ch = self.channels.pop(serial, None)
        if ch:
            ch.stop()

    def stop_all(self):
        for serial in list(self.channels):
            self.stop(serial)
