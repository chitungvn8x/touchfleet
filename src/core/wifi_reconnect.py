# src/core/wifi_reconnect.py
"""Remembers phones used over Wi-Fi and connects them again: adb itself forgets them when it restarts."""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, Iterable, List, Optional, Set

ADB_PORT = 5037
PROBE_TIMEOUT_SEC = 1.5
CONNECT_TIMEOUT_SEC = 12
RETRY_AFTER_SEC = 30  # after a phone answered but adb could not connect


def is_wifi_address(serial: str) -> bool:
    """True for 'ip:port' of another device. Phones found by mDNS are left out: adb reconnects those itself."""
    m = re.fullmatch(r"(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})", serial)
    return bool(m) and not m.group(1).startswith("127.") and 0 < int(m.group(2)) < 65536


class WifiReconnector:
    """
    `update()` is called with the phones online now, after every scan. Missing ones are connected on a
    worker thread, so neither the window nor the scan waits for phones that are switched off.
    """
    def __init__(self, adb_path: str, file_path: str, on_connected: Callable[[], None], known: Iterable[str] = ()):
        self.adb_path = adb_path
        self.file_path = file_path
        self.on_connected = on_connected  # called from the worker thread
        self.enabled = True
        self.phones: Set[str] = set()
        self._retry_at: Dict[str, float] = {}
        self._worker: Optional[threading.Thread] = None
        self._stopped = False
        self._load(known)

    def _load(self, known: Iterable[str]):
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.enabled = bool(data.get("enabled", True))
            self.phones = {str(s) for s in data.get("phones", []) if is_wifi_address(str(s))}
        except FileNotFoundError:
            self.phones = {s for s in known if is_wifi_address(s)}
        except Exception as e:
            print(f"[WifiReconnector] Failed to load Wi-Fi phones: {e}")

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump({"enabled": self.enabled, "phones": sorted(self.phones)}, f, indent=2)
        except Exception as e:
            print(f"[WifiReconnector] Failed to save Wi-Fi phones: {e}")

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        self._retry_at.clear()
        self._save()

    def stop(self):
        self._stopped = True

    def update(self, online: Iterable[str]):
        online = set(online)
        new = {s for s in online if is_wifi_address(s)} - self.phones
        if new:
            self.phones |= new
            self._save()
        now = time.monotonic()
        missing = sorted(s for s in self.phones - online if self._retry_at.get(s, 0) <= now)
        if not self.enabled or self._stopped or not missing or (self._worker and self._worker.is_alive()):
            return
        self._worker = threading.Thread(target=self._reconnect, args=(missing,), daemon=True)
        self._worker.start()

    def _reconnect(self, serials: List[str]):
        try:
            with ThreadPoolExecutor(max_workers=16) as ex:
                answering = [s for s, ok in zip(serials, ex.map(self._answers, serials)) if ok]
            if not answering:
                return
            states = self._states()
            with ThreadPoolExecutor(max_workers=4) as ex:
                results = list(ex.map(lambda s: self._connect(s, states.get(s)), answering))
            if any(results) and not self._stopped:
                self.on_connected()
        except Exception as e:
            print(f"[WifiReconnector] {e}")

    @staticmethod
    def _answers(serial: str) -> bool:
        host, port = serial.rsplit(":", 1)
        try:
            with socket.create_connection((host, int(port)), timeout=PROBE_TIMEOUT_SEC):
                return True
        except OSError:
            return False

    def _adb(self, *args: str) -> str:
        res = subprocess.run(
            [self.adb_path, "-P", str(ADB_PORT), *args], stdin=subprocess.DEVNULL, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=CONNECT_TIMEOUT_SEC,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        return res.stdout + res.stderr

    def _states(self) -> Dict[str, str]:
        rows = (line.split() for line in self._adb("devices").splitlines()[1:])
        return {r[0]: r[1] for r in rows if len(r) >= 2}

    def _connect(self, serial: str, state: Optional[str]) -> bool:
        if self._stopped or not self.enabled or state == "device":
            return False
        out = ""
        # "unauthorized" waits for the user to accept on the phone; connecting again would only ask again
        if state != "unauthorized":
            try:
                if state:  # adb keeps a dead connection as "offline" and would answer "already connected"
                    self._adb("disconnect", serial)
                out = self._adb("connect", serial).strip()
            except Exception as e:
                out = str(e)
        if out.startswith("connected to"):
            self._retry_at.pop(serial, None)
            print(f"[WifiReconnector] Reconnected {serial}")
            return True
        self._retry_at[serial] = time.monotonic() + RETRY_AFTER_SEC
        print(f"[WifiReconnector] Could not connect {serial}: {out or state}")
        return False
