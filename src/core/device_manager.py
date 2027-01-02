# src/core/device_manager.py
import os
import json
import sys
import re
import shutil
import socket
import subprocess
from dataclasses import dataclass
from typing import List, Optional, Dict

def default_device_names_path() -> str:
    """User-level JSON file with the custom phone names."""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "TouchFleet", "device_names.json")
    legacy = os.path.join(base, "AndroidTouchSync", "device_names.json")  # the app's name before 1.0
    if not os.path.exists(path) and os.path.exists(legacy):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(legacy, path)
        except OSError:
            return legacy
    return path

@dataclass
class AndroidDevice:
    serial: str
    model: str
    product: str
    width: int = 1080
    height: int = 2400
    orientation: int = 0
    touch_min_x: int = 0
    touch_max_x: int = 4095
    touch_min_y: int = 0
    touch_max_y: int = 4095
    touch_device_node: Optional[str] = None
    top_inset: int = 0
    bottom_inset: int = 0
    adb_port: int = 5037
    is_master: bool = False
    is_slave: bool = False
    is_online: bool = True
    custom_name: str = ""

    @property
    def display_name(self) -> str:
        return self.custom_name.strip() or self.model

    @property
    def connection_type(self) -> str:
        """How the device is connected: 'usb', 'wifi' or 'emulator'."""
        host = self.serial.rsplit(":", 1)[0] if re.search(r":\d+$", self.serial) else ""
        if (self.serial.startswith("emulator-") or host in ("127.0.0.1", "localhost", "[::1]")
                or str(self.product).startswith(("sdk_", "vbox"))):
            return "emulator"
        if host or "._adb" in self.serial:
            return "wifi"
        return "usb"

class DeviceManager:
    """Manages connected Android devices via ADB across multiple ADB server ports."""
    def __init__(self, adb_path: str, adb_ports: Optional[List[int]] = None, names_file: Optional[str] = None):
        self.adb_path = adb_path
        self._configured_ports = adb_ports
        self.names_file = names_file or default_device_names_path()
        self.custom_names: Dict[str, str] = self._load_custom_names()
        self.devices: Dict[str, AndroidDevice] = {}
        self._cached_ports: List[int] = [5037]
        self._last_port_scan: float = 0.0

    def _load_custom_names(self) -> Dict[str, str]:
        try:
            if os.path.exists(self.names_file):
                with open(self.names_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return {str(k): str(v).strip() for k, v in data.items() if str(v).strip()}
        except Exception as e:
            print(f"[DeviceManager] Failed to load device names: {e}")
        return {}

    def _save_custom_names(self):
        try:
            os.makedirs(os.path.dirname(self.names_file), exist_ok=True)
            with open(self.names_file, "w", encoding="utf-8") as f:
                json.dump(self.custom_names, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[DeviceManager] Failed to save device names: {e}")

    def _load_serials(self, file_name: str) -> List[str]:
        try:
            with open(os.path.join(os.path.dirname(self.names_file), file_name), "r", encoding="utf-8") as f:
                return [str(s) for s in json.load(f)]
        except FileNotFoundError:
            pass
        except Exception as e:
            print(f"[DeviceManager] Failed to load {file_name}: {e}")
        return []

    def _save_serials(self, file_name: str, serials: List[str]):
        try:
            os.makedirs(os.path.dirname(self.names_file), exist_ok=True)
            with open(os.path.join(os.path.dirname(self.names_file), file_name), "w", encoding="utf-8") as f:
                json.dump(serials, f, indent=2)
        except Exception as e:
            print(f"[DeviceManager] Failed to save {file_name}: {e}")

    def load_view_only(self) -> set:
        """Serials of the phones that were left in view-only mode."""
        return set(self._load_serials("view_only.json"))

    def save_view_only(self, serials):
        self._save_serials("view_only.json", sorted(serials))

    def load_phone_order(self) -> List[str]:
        """Serials in the order the phones are laid out, including phones that are not connected now."""
        return list(dict.fromkeys(self._load_serials("phone_order.json")))

    def save_phone_order(self, serials):
        self._save_serials("phone_order.json", list(serials))

    def get_custom_name(self, serial: str) -> str:
        return self.custom_names.get(serial, "")

    def set_custom_name(self, serial: str, name: str):
        clean = (name or "").strip()
        if clean:
            self.custom_names[serial] = clean
        else:
            self.custom_names.pop(serial, None)
        if serial in self.devices:
            self.devices[serial].custom_name = clean
        self._save_custom_names()

    def get_active_adb_ports(self) -> List[int]:
        """Detects active ADB server ports (always includes 5037, plus any open in 5038..5045) in parallel. Caches for 10s."""
        if self._configured_ports:
            return list(self._configured_ports)

        import time
        from concurrent.futures import ThreadPoolExecutor

        now = time.time()
        if now - self._last_port_scan < 10.0 and self._cached_ports:
            return list(self._cached_ports)

        candidate_ports = list(range(5038, 5046))

        def _probe_port(p: int) -> Optional[int]:
            try:
                with socket.create_connection(("127.0.0.1", p), timeout=0.25) as s:
                    s.sendall(b"000Chost:version")
                    if s.recv(4) == b"OKAY":
                        return p
            except Exception:
                if p in self._cached_ports:
                    # Re-check once with longer timeout before dropping a previously active port
                    try:
                        with socket.create_connection(("127.0.0.1", p), timeout=0.5) as s:
                            s.sendall(b"000Chost:version")
                            if s.recv(4) == b"OKAY":
                                return p
                    except Exception:
                        pass
            return None

        ports = [5037]
        with ThreadPoolExecutor(max_workers=len(candidate_ports)) as ex:
            for res in ex.map(_probe_port, candidate_ports):
                if res is not None:
                    ports.append(res)

        self._cached_ports = sorted(ports)
        self._last_port_scan = now
        return list(self._cached_ports)

    def discover_devices(self) -> List[AndroidDevice]:
        """Discovers devices connected across all active ADB server ports without killing servers."""
        from concurrent.futures import ThreadPoolExecutor

        active_ports = self.get_active_adb_ports()
        found_serials = set()
        new_devices: List[AndroidDevice] = []

        for port in active_ports:
            try:
                cmd = [self.adb_path, "-P", str(port), "devices", "-l"]
                res = subprocess.run(
                    cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=8,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                )
                lines = res.stdout.strip().splitlines()
            except Exception as e:
                print(f"[DeviceManager] Error running adb devices on port {port}: {e}")
                continue

            for line in lines[1:]:
                line = line.strip()
                if not line or line.startswith("*"):
                    continue
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device":
                    serial = parts[0]
                    found_serials.add(serial)
                    model = "Unknown"
                    product = "Unknown"
                    for part in parts[2:]:
                        if part.startswith("model:"):
                            model = part.split(":", 1)[1]
                        elif part.startswith("product:"):
                            product = part.split(":", 1)[1]

                    if serial not in self.devices:
                        dev = AndroidDevice(
                            serial=serial, model=model, product=product, adb_port=port,
                            custom_name=self.get_custom_name(serial)
                        )
                        self.devices[serial] = dev
                        new_devices.append(dev)
                    else:
                        dev = self.devices[serial]
                        dev.adb_port = port
                        dev.is_online = True
                        dev.custom_name = self.get_custom_name(serial)
                        if model != "Unknown":
                            dev.model = model
                        if product != "Unknown":
                            dev.product = product
                        # Only query if screen size is uninitialized
                        if dev.width == 1080 and dev.height == 2400 and not dev.touch_device_node:
                            new_devices.append(dev)

        if new_devices:
            with ThreadPoolExecutor(max_workers=min(6, len(new_devices))) as ex:
                list(ex.map(self._query_device_properties, new_devices))

        for s in list(self.devices.keys()):
            if s not in found_serials:
                self.devices[s].is_online = False

        return [d for d in self.devices.values() if d.is_online]

    def _query_device_properties(self, dev: AndroidDevice):
        """Query screen resolution, orientation, and touch bounds."""
        try:
            res = subprocess.run(
                [self.adb_path, "-P", str(dev.adb_port), "-s", dev.serial, "shell", "wm", "size"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            # Physical size: 1440x2960\nOverride size: 540x1110
            matches = re.findall(r"(\d+)x(\d+)", res.stdout)
            if matches:
                # Last match is override size if present, otherwise physical
                dev.width = int(matches[-1][0])
                dev.height = int(matches[-1][1])
        except Exception:
            pass

        try:
            res_disp = subprocess.run(
                [self.adb_path, "-P", str(dev.adb_port), "-s", dev.serial, "shell", "dumpsys", "window", "displays"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            m = re.search(r"mDisplayCutout=DisplayCutout\{insets=Rect\((\d+),\s*(\d+)\s*-\s*(\d+),\s*(\d+)\)", res_disp.stdout)
            if m:
                dev.top_inset = int(m.group(2))
                dev.bottom_inset = int(m.group(4))
            else:
                dev.top_inset = 0
                dev.bottom_inset = 0
        except Exception:
            dev.top_inset = 0
            dev.bottom_inset = 0

        # Automatic fallback for S10+ or 19:9 Samsung devices if cutout was not reported
        if dev.top_inset == 0 and (dev.height == 2280 or "G975" in dev.model or "S10" in dev.model):
            dev.top_inset = 107

        try:
            res = subprocess.run(
                [self.adb_path, "-P", str(dev.adb_port), "-s", dev.serial, "shell", "getevent", "-p"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            # Parse candidate input devices from getevent -p
            candidates = []
            cur_cand = None
            for line in res.stdout.splitlines():
                node_match = re.search(r"add device \d+:\s*(/dev/input/\w+)", line)
                if node_match:
                    if cur_cand and cur_cand.get("has_mt_x") and cur_cand.get("has_mt_y"):
                        candidates.append(cur_cand)
                    cur_cand = {
                        "node": node_match.group(1),
                        "name": "",
                        "props": "",
                        "min_x": 0, "max_x": 4095,
                        "min_y": 0, "max_y": 4095,
                        "has_mt_x": False,
                        "has_mt_y": False
                    }
                    continue

                if cur_cand is not None:
                    name_match = re.search(r'name:\s*"([^"]+)"', line)
                    if name_match:
                        cur_cand["name"] = name_match.group(1)

                    prop_match = re.search(r'(INPUT_PROP_\w+)', line)
                    if prop_match:
                        cur_cand["props"] += " " + prop_match.group(1)

                    m35 = re.search(r"0035\s*:\s*value \d+, min (\d+), max (\d+)", line)
                    if m35:
                        cur_cand["min_x"] = int(m35.group(1))
                        cur_cand["max_x"] = int(m35.group(2))
                        cur_cand["has_mt_x"] = True

                    m36 = re.search(r"0036\s*:\s*value \d+, min (\d+), max (\d+)", line)
                    if m36:
                        cur_cand["min_y"] = int(m36.group(1))
                        cur_cand["max_y"] = int(m36.group(2))
                        cur_cand["has_mt_y"] = True

            if cur_cand and cur_cand.get("has_mt_x") and cur_cand.get("has_mt_y"):
                candidates.append(cur_cand)

            if candidates:
                def score_candidate(c):
                    score = 0
                    props = c["props"]
                    name = c["name"].lower()
                    if "INPUT_PROP_DIRECT" in props:
                        score += 50
                    if "touchscreen" in name:
                        score += 30
                    elif "touch" in name:
                        score += 10
                    if "INPUT_PROP_POINTER" in props:
                        score -= 20
                    if "pad" in name:
                        score -= 10
                    return score

                best = max(candidates, key=score_candidate)
                dev.touch_device_node = best["node"]
                dev.touch_min_x = best["min_x"]
                dev.touch_max_x = best["max_x"]
                dev.touch_min_y = best["min_y"]
                dev.touch_max_y = best["max_y"]
            else:
                dev.touch_device_node = None
        except Exception:
            pass
