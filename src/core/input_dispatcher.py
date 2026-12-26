# src/core/input_dispatcher.py
import sys
import queue
import threading
import subprocess
import time
from typing import Dict, List, Optional, Tuple, Set
from src.core.gesture_normalizer import GestureNormalizer
from src.core.input_event_log import log_input_command

class DeviceShellWorker:
    """Manages an asynchronous command queue for a single Android device via adb shell."""
    def __init__(self, adb_path: str, serial: str, width: int = 1080, height: int = 2400, orientation: int = 0, mock_mode: bool = False, adb_port: int = 5037, top_inset: int = 0, bottom_inset: int = 0):
        self.adb_path = adb_path
        self.serial = serial
        self.width = width
        self.height = height
        self.orientation = orientation
        self.mock_mode = mock_mode
        self.adb_port = adb_port
        self.top_inset = top_inset
        self.bottom_inset = bottom_inset

        self.lock = threading.Lock()
        self.queue: queue.Queue = queue.Queue(maxsize=100)
        self.running = True
        self.thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.proc: Optional[subprocess.Popen] = None
        self.sent_commands: List[str] = []  # For testing / verification

        if not self.mock_mode:
            self._start_shell()
        self.thread.start()

    def _start_shell(self):
        with self.lock:
            self._start_shell_unlocked()

    def _start_shell_unlocked(self):
        if self.proc:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None
        try:
            cmd = [self.adb_path, "-P", str(self.adb_port), "-s", self.serial, "shell"]
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
        except Exception as e:
            print(f"[DeviceShellWorker] Failed to start persistent shell for {self.serial} on port {self.adb_port}: {e}")

    def send_command(self, cmd_str: str):
        if not self.running:
            return
        try:
            self.queue.put_nowait(cmd_str)
        except queue.Full:
            # Drop older move events to avoid backlog
            try:
                _ = self.queue.get_nowait()
                self.queue.put_nowait(cmd_str)
            except Exception:
                pass

    def _worker_loop(self):
        while self.running:
            try:
                cmd_str = self.queue.get(timeout=0.2)
            except queue.Empty:
                continue

            self.sent_commands.append(cmd_str)

            if not self.mock_mode:
                with self.lock:
                    if self.proc is None or self.proc.poll() is not None or not self.proc.stdin:
                        self._start_shell_unlocked()

                    if self.proc and self.proc.stdin:
                        log_input_command(self.serial, cmd_str, self.width, self.height)
                        try:
                            self.proc.stdin.write(cmd_str + "\n")
                            self.proc.stdin.flush()
                        except Exception as e:
                            print(f"[DeviceShellWorker] Stdin write error on {self.serial}: {e}")
                            self._start_shell_unlocked()
                            if self.proc and self.proc.stdin:
                                try:
                                    self.proc.stdin.write(cmd_str + "\n")
                                    self.proc.stdin.flush()
                                except Exception:
                                    pass

            self.queue.task_done()

    def stop(self):
        self.running = False
        with self.lock:
            if self.proc:
                try:
                    if self.proc.stdin:
                        self.proc.stdin.close()
                    self.proc.terminate()
                except Exception:
                    pass
                self.proc = None

class InputDispatcher:
    """Dispatches touch gestures to Master (if PC mouse) and Slaves (if sync ON)."""
    def __init__(self, adb_path: str, mock_mode: bool = False):
        self.adb_path = adb_path
        self.mock_mode = mock_mode

        self.sync_enabled: bool = False
        self.master_serial: Optional[str] = None
        self.slave_serials: Set[str] = set()
        self.input_mode: str = "Both"  # "PC Mouse", "Physical Touch", "Both"
        self.view_only: Set[str] = set()  # phones that take no input from this app at all

        self.workers: Dict[str, DeviceShellWorker] = {}
        self.device_dimensions: Dict[str, Tuple[int, int, int]] = {}  # (w, h, orientation)

        # Anti-duplicate tracking
        self.last_event_time: float = 0.0
        self.last_event_type: str = ""
        self.gesture_counter: int = 0
        self.dispatch_history: List[dict] = []

    def register_device(self, serial: str, width: int, height: int, orientation: int = 0, adb_port: int = 5037, top_inset: int = 0, bottom_inset: int = 0):
        self.device_dimensions[serial] = (width, height, orientation, top_inset, bottom_inset)
        if serial not in self.workers:
            self.workers[serial] = DeviceShellWorker(
                self.adb_path, serial, width, height, orientation, mock_mode=self.mock_mode, adb_port=adb_port,
                top_inset=top_inset, bottom_inset=bottom_inset
            )
        else:
            old_port = self.workers[serial].adb_port
            self.workers[serial].adb_port = adb_port
            self.workers[serial].width = width
            self.workers[serial].height = height
            self.workers[serial].orientation = orientation
            self.workers[serial].top_inset = top_inset
            self.workers[serial].bottom_inset = bottom_inset
            if old_port != adb_port:
                print(f"[InputDispatcher] ADB port changed for {serial}: {old_port} -> {adb_port}, restarting worker shell...")
                self.workers[serial]._start_shell()

    def set_master(self, serial: Optional[str]):
        if self.master_serial != serial:
            self.master_serial = serial
            if serial and serial in self.slave_serials:
                self.slave_serials.remove(serial)

    def set_slave(self, serial: str, is_slave: bool):
        if is_slave:
            if serial != self.master_serial:
                self.slave_serials.add(serial)
        else:
            self.slave_serials.discard(serial)

    def set_sync(self, enabled: bool):
        self.sync_enabled = enabled

    def set_input_mode(self, mode: str):
        if mode in ("PC Mouse", "Physical Touch", "Both"):
            self.input_mode = mode

    def dispatch_tap(self, *args, **kwargs):
        """
        Dispatches tap event.
        Signature: dispatch_tap(origin_serial: str, norm_x: float, norm_y: float, source: str = "PC Mouse")
        Also supports legacy: dispatch_tap(norm_x: float, norm_y: float, source: str = "PC Mouse")
        """
        if len(args) >= 3 and isinstance(args[0], str):
            origin_serial = args[0]
            norm_x = args[1]
            norm_y = args[2]
            source = args[3] if len(args) > 3 else kwargs.get("source", "PC Mouse")
        elif len(args) >= 2:
            origin_serial = self.master_serial
            norm_x = args[0]
            norm_y = args[1]
            source = args[2] if len(args) > 2 else kwargs.get("source", "PC Mouse")
        else:
            return

        if not self._should_dispatch(source):
            return

        self.gesture_counter += 1
        gid = f"G{self.gesture_counter:04d}"
        targets = self._get_target_serials(origin_serial, source)

        print(f"[DISPATCH {gid}] Source={source} | Origin={origin_serial} | Master={self.master_serial} | Action=TAP({norm_x:.3f}, {norm_y:.3f}) | Targets={targets}")
        self.dispatch_history.append({
            "id": gid, "source": source, "origin": origin_serial, "master": self.master_serial,
            "action": "TAP", "coords": (norm_x, norm_y), "targets": list(targets), "time": time.time()
        })

        src_info = self.device_dimensions.get(origin_serial) if origin_serial else None
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                if src_info:
                    src_w, src_h = src_info[0], src_info[1]
                    src_top = src_info[3] if len(src_info) >= 5 else 0
                    src_bot = src_info[4] if len(src_info) >= 5 else 0
                else:
                    src_w, src_h = worker.width, worker.height
                    src_top, src_bot = worker.top_inset, worker.bottom_inset

                dx, dy = GestureNormalizer.map_normalized_to_target(
                    norm_x, norm_y,
                    src_w=src_w, src_h=src_h, src_top_inset=src_top, src_bot_inset=src_bot,
                    dst_w=worker.width, dst_h=worker.height, dst_top_inset=worker.top_inset, dst_bot_inset=worker.bottom_inset,
                    dst_orientation=worker.orientation
                )
                worker.send_command(f"input tap {dx} {dy}")

    def dispatch_long_press(self, *args, **kwargs):
        """
        Dispatches long press event (implemented via swipe on same coordinate).
        Signature: dispatch_long_press(origin_serial: str, norm_x: float, norm_y: float, duration_ms: int, source: str = "PC Mouse")
        Also supports legacy: dispatch_long_press(norm_x: float, norm_y: float, duration_ms: int, source: str = "PC Mouse")
        """
        if len(args) >= 4 and isinstance(args[0], str):
            origin_serial = args[0]
            norm_x = args[1]
            norm_y = args[2]
            duration_ms = args[3]
            source = args[4] if len(args) > 4 else kwargs.get("source", "PC Mouse")
        elif len(args) >= 3:
            origin_serial = self.master_serial
            norm_x = args[0]
            norm_y = args[1]
            duration_ms = args[2]
            source = args[3] if len(args) > 3 else kwargs.get("source", "PC Mouse")
        else:
            return

        if not self._should_dispatch(source):
            return

        self.gesture_counter += 1
        gid = f"G{self.gesture_counter:04d}"
        targets = self._get_target_serials(origin_serial, source)

        print(f"[DISPATCH {gid}] Source={source} | Origin={origin_serial} | Master={self.master_serial} | Action=LONGPRESS({norm_x:.3f}, {norm_y:.3f}, dur={duration_ms}ms) | Targets={targets}")
        self.dispatch_history.append({
            "id": gid, "source": source, "origin": origin_serial, "master": self.master_serial,
            "action": "LONGPRESS", "coords": (norm_x, norm_y), "duration": duration_ms, "targets": list(targets), "time": time.time()
        })

        src_info = self.device_dimensions.get(origin_serial) if origin_serial else None
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                if src_info:
                    src_w, src_h = src_info[0], src_info[1]
                    src_top = src_info[3] if len(src_info) >= 5 else 0
                    src_bot = src_info[4] if len(src_info) >= 5 else 0
                else:
                    src_w, src_h = worker.width, worker.height
                    src_top, src_bot = worker.top_inset, worker.bottom_inset

                dx, dy = GestureNormalizer.map_normalized_to_target(
                    norm_x, norm_y,
                    src_w=src_w, src_h=src_h, src_top_inset=src_top, src_bot_inset=src_bot,
                    dst_w=worker.width, dst_h=worker.height, dst_top_inset=worker.top_inset, dst_bot_inset=worker.bottom_inset,
                    dst_orientation=worker.orientation
                )
                dur = max(400, int(duration_ms))
                worker.send_command(f"input swipe {dx} {dy} {dx} {dy} {dur}")

    def dispatch_swipe(self, *args, **kwargs):
        """
        Dispatches swipe event.
        Signature: dispatch_swipe(origin_serial: str, start_nx: float, start_ny: float, end_nx: float, end_ny: float, duration_ms: int, source: str = "PC Mouse")
        Also supports legacy: dispatch_swipe(start_nx: float, start_ny: float, end_nx: float, end_ny: float, duration_ms: int, source: str = "PC Mouse")
        """
        if len(args) >= 6 and isinstance(args[0], str):
            origin_serial = args[0]
            start_nx = args[1]
            start_ny = args[2]
            end_nx = args[3]
            end_ny = args[4]
            duration_ms = args[5]
            source = args[6] if len(args) > 6 else kwargs.get("source", "PC Mouse")
        elif len(args) >= 5:
            origin_serial = self.master_serial
            start_nx = args[0]
            start_ny = args[1]
            end_nx = args[2]
            end_ny = args[3]
            duration_ms = args[4]
            source = args[5] if len(args) > 5 else kwargs.get("source", "PC Mouse")
        else:
            return

        if not self._should_dispatch(source):
            return

        self.gesture_counter += 1
        gid = f"G{self.gesture_counter:04d}"
        targets = self._get_target_serials(origin_serial, source)

        print(f"[DISPATCH {gid}] Source={source} | Origin={origin_serial} | Master={self.master_serial} | Action=SWIPE(({start_nx:.3f}, {start_ny:.3f})->({end_nx:.3f}, {end_ny:.3f}), dur={duration_ms}ms) | Targets={targets}")
        self.dispatch_history.append({
            "id": gid, "source": source, "origin": origin_serial, "master": self.master_serial,
            "action": "SWIPE", "coords": (start_nx, start_ny, end_nx, end_ny), "duration": duration_ms, "targets": list(targets), "time": time.time()
        })

        src_info = self.device_dimensions.get(origin_serial) if origin_serial else None
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                if src_info:
                    src_w, src_h = src_info[0], src_info[1]
                    src_top = src_info[3] if len(src_info) >= 5 else 0
                    src_bot = src_info[4] if len(src_info) >= 5 else 0
                else:
                    src_w, src_h = worker.width, worker.height
                    src_top, src_bot = worker.top_inset, worker.bottom_inset

                sx, sy = GestureNormalizer.map_normalized_to_target(
                    start_nx, start_ny,
                    src_w=src_w, src_h=src_h, src_top_inset=src_top, src_bot_inset=src_bot,
                    dst_w=worker.width, dst_h=worker.height, dst_top_inset=worker.top_inset, dst_bot_inset=worker.bottom_inset,
                    dst_orientation=worker.orientation
                )
                ex, ey = GestureNormalizer.map_normalized_to_target(
                    end_nx, end_ny,
                    src_w=src_w, src_h=src_h, src_top_inset=src_top, src_bot_inset=src_bot,
                    dst_w=worker.width, dst_h=worker.height, dst_top_inset=worker.top_inset, dst_bot_inset=worker.bottom_inset,
                    dst_orientation=worker.orientation
                )
                dur = max(50, int(duration_ms))
                worker.send_command(f"input swipe {sx} {sy} {ex} {ey} {dur}")

    def dispatch_motion(self, *args, **kwargs):
        """
        Dispatches raw motionevent DOWN/MOVE/UP.
        Signature: dispatch_motion(origin_serial: str, action: str, norm_x: float, norm_y: float, source: str = "Physical Touch")
        Also supports legacy: dispatch_motion(action: str, norm_x: float, norm_y: float, source: str = "Physical Touch")
        """
        if len(args) >= 4 and isinstance(args[1], str) and args[1].upper() in ("DOWN", "MOVE", "UP"):
            origin_serial = args[0]
            action = args[1].upper()
            norm_x = args[2]
            norm_y = args[3]
            source = args[4] if len(args) > 4 else kwargs.get("source", "Physical Touch")
        elif len(args) >= 3:
            origin_serial = self.master_serial
            action = args[0].upper()
            norm_x = args[1]
            norm_y = args[2]
            source = args[3] if len(args) > 3 else kwargs.get("source", "Physical Touch")
        else:
            return

        if not self._should_dispatch(source):
            return

        targets = self._get_target_serials(origin_serial, source)
        src_info = self.device_dimensions.get(origin_serial) if origin_serial else None
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                if src_info:
                    src_w, src_h = src_info[0], src_info[1]
                    src_top = src_info[3] if len(src_info) >= 5 else 0
                    src_bot = src_info[4] if len(src_info) >= 5 else 0
                else:
                    src_w, src_h = worker.width, worker.height
                    src_top, src_bot = worker.top_inset, worker.bottom_inset

                dx, dy = GestureNormalizer.map_normalized_to_target(
                    norm_x, norm_y,
                    src_w=src_w, src_h=src_h, src_top_inset=src_top, src_bot_inset=src_bot,
                    dst_w=worker.width, dst_h=worker.height, dst_top_inset=worker.top_inset, dst_bot_inset=worker.bottom_inset,
                    dst_orientation=worker.orientation
                )
                worker.send_command(f"input motionevent {action} {dx} {dy}")

    def dispatch_text(self, origin_serial: Optional[str], text: str, source: str = "PC Keyboard"):
        """Dispatches printable text input to target device(s)."""
        if not text or not self._should_dispatch(source):
            return
        targets = self._get_target_serials(origin_serial or self.master_serial, source)
        # Escape single quotes for sh and spaces as %s for Android input text
        safe_text = text.replace(" ", "%s").replace("'", "'\\''")
        cmd = f"input text '{safe_text}'"
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                worker.send_command(cmd)

    def dispatch_keyevent(self, origin_serial: Optional[str], keycode: int, source: str = "PC Keyboard"):
        """Dispatches an Android KEYCODE_* event to target device(s)."""
        if not self._should_dispatch(source):
            return
        targets = self._get_target_serials(origin_serial or self.master_serial, source)
        cmd = f"input keyevent {int(keycode)}"
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                worker.send_command(cmd)

    def dispatch_keycombination(self, origin_serial: Optional[str], modifier_keycode: int, keycode: int, source: str = "PC Keyboard"):
        """Dispatches a modifier + key combination (e.g. Ctrl+A/C/V) to target device(s)."""
        if not self._should_dispatch(source):
            return
        targets = self._get_target_serials(origin_serial or self.master_serial, source)
        cmd = f"input keycombination {int(modifier_keycode)} {int(keycode)}"
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                worker.send_command(cmd)

    def dispatch_lock_screen(self, serials: Optional[List[str]] = None):
        """Locks/sleeps screens on target devices (or all registered devices) via KEYCODE_SLEEP (223)."""
        targets = list(serials) if serials is not None else list(self.workers.keys())
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                worker.send_command("input keyevent 223")

    def dispatch_unlock_screen(self, serials: Optional[List[str]] = None):
        """Wakes and dismisses keyguard on target devices (or all registered devices)."""
        targets = list(serials) if serials is not None else list(self.workers.keys())
        for serial in targets:
            worker = self.workers.get(serial)
            if worker:
                worker.send_command("input keyevent 224 && wm dismiss-keyguard")

    def pinch_targets(self, origin_serial: str) -> List[str]:
        """Phones a zoom button acts on: synced like a click. The input mode does not matter, it is an explicit button."""
        return self._get_target_serials(origin_serial, "PC Mouse")

    def _should_dispatch(self, source: str) -> bool:
        if source in ("PC Mouse", "PC Keyboard") and self.input_mode not in ("PC Mouse", "Both"):
            return False
        if source == "Physical Touch" and self.input_mode not in ("Physical Touch", "Both"):
            return False
        return True

    def _get_target_serials(self, origin_serial: Optional[str], source: str) -> List[str]:
        targets = []
        if source in ("PC Mouse", "PC Keyboard"):
            if (origin_serial or self.master_serial) in self.view_only:
                return []  # a locked Master does not pass PC input on to its Slaves either
            # If user interacted with the Master AND sync is ON AND at least 1 slave is selected:
            if origin_serial and origin_serial == self.master_serial and self.sync_enabled and len(self.slave_serials) > 0:
                targets.append(self.master_serial)
                targets.extend(sorted(list(self.slave_serials)))
            elif origin_serial:
                # Independent control: ONLY the clicked/active phone receives the event!
                targets.append(origin_serial)
            elif self.master_serial:
                targets.append(self.master_serial)
        elif source == "Physical Touch":
            # Physical touch occurred physically on Master phone.
            # Master must NEVER receive the touch echoed back!
            # Only dispatch to selected Slaves if Sync is ON and at least 1 slave is selected!
            if self.sync_enabled and len(self.slave_serials) > 0:
                targets.extend(sorted(list(self.slave_serials)))

        # Deduplicate preserving order and filter for active devices
        seen = set()
        out = []
        for s in targets:
            if s and s not in seen and s not in self.view_only and (s in self.workers or self.mock_mode):
                seen.add(s)
                out.append(s)
        return out

    def stop_all(self):
        for w in self.workers.values():
            w.stop()
        self.workers.clear()
