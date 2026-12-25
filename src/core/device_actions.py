# src/core/device_actions.py
"""One-off commands for a single phone (reboot, install, files, apps). All calls block: run them off the GUI thread."""
import os
import posixpath
import re
import shlex
import subprocess
import sys
import time
from typing import Dict, Iterable, List, NamedTuple, Optional, Tuple

PHONE_IMPORT_DIR = "/sdcard/Download"

INSTALL_ERRORS = {
    "INSTALL_FAILED_VERSION_DOWNGRADE": "phone đang có bản mới hơn",
    "INSTALL_FAILED_UPDATE_INCOMPATIBLE": "bản đang cài có chữ ký khác, cần gỡ bản cũ trước",
    "INSTALL_FAILED_INSUFFICIENT_STORAGE": "phone không đủ bộ nhớ",
    "INSTALL_FAILED_NO_MATCHING_ABIS": "APK không hỗ trợ loại CPU của phone",
    "INSTALL_FAILED_OLDER_SDK": "phiên bản Android của phone quá cũ",
    "INSTALL_FAILED_MISSING_SPLIT": "đây chỉ là một phần của app (split APK)",
    "INSTALL_FAILED_USER_RESTRICTED": "phone đang chặn cài qua USB, hãy cho phép trong Tùy chọn nhà phát triển",
}


class ActionError(Exception):
    """A phone command failed; the message is meant for the user."""


def unique_name(name: str, taken: Iterable[str]) -> str:
    """'a.txt' -> 'a (1).txt' when already taken (case-insensitive), so nothing is overwritten."""
    used = {t.lower() for t in taken}
    stem, ext = os.path.splitext(name)
    out, i = name, 1
    while out.lower() in used:
        out = f"{stem} ({i}){ext}"
        i += 1
    return out


def windows_safe_name(name: str) -> str:
    """Android allows characters in file names that Windows does not."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(" .") or "file"


def parse_last_used(text: str) -> List[str]:
    """Packages from `dumpsys usagestats`, most recently used first.

    Apps with no time on screen are dropped: assistants and the like get "used" in the background.
    """
    last: Dict[str, str] = {}
    on_screen = set()
    for pkg, rest, when in re.findall(r'package=(\S+) (.*?)lastTimeUsed="(\d{4}-[^"]+)"', text):
        if 'totalTimeUsed="00:00"' not in rest:
            on_screen.add(pkg)
        if not when.startswith("1970") and when > last.get(pkg, ""):
            last[pkg] = when
    return sorted(on_screen & last.keys(), key=lambda p: last[p], reverse=True)


class PhoneTask(NamedTuple):
    task_id: int
    stack_id: Optional[int]  # id for `am stack remove`; None when the app is not running any more
    package: str
    visible: bool


def parse_tasks(text: str, home_package: str = "") -> List[PhoneTask]:
    """Parses `dumpsys activity recents` (Android 10 to 14), most recent first, like the phone's own overview."""
    tasks = []
    for block in re.split(r"^\s*\* Recent #\d+: ", text, flags=re.M)[1:]:
        head = block.split("\n", 1)[0]
        tid = re.search(r"#(\d+)", head)
        cmp_ = (re.search(r"\bcmp=([\w.]+)/", block) or re.search(r"mActivityComponent=([\w.]+)/", block)
                or re.search(r"realActivity=\{?([\w.]+)/", block))
        kind = re.search(r"\btype=(\w+)", head)
        if not tid or not cmp_ or (kind and kind.group(1) != "standard") or cmp_.group(1) == home_package:
            continue
        visible = "visible=true" in head
        flags = re.search(r"\bflg=0x([0-9a-f]+)", block)
        if flags and int(flags.group(1), 16) & 0x00800000 and not visible:
            continue  # FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS: the phone hides it too
        # Up to Android 11 `am stack remove` takes the stack id, from 12 on the task id
        stack = re.search(r"\bStackId=(-?\d+)", head)
        sid = int(stack.group(1)) if stack else int(tid.group(1))
        tasks.append(PhoneTask(int(tid.group(1)), sid if sid > 0 else None, cmp_.group(1), visible))
    return tasks


class DeviceActions:
    def __init__(self, adb_path: str, serial: str, adb_port: int = 5037, dry_run: bool = False):
        self.adb_path = adb_path
        self.serial = serial
        self.adb_port = adb_port
        self.dry_run = dry_run  # commands that change the phone are only printed

    def _adb(self, *args: str, timeout: float = 20, changes: bool = False) -> str:
        if changes and self.dry_run:
            print(f"[DeviceActions] dry run {self.serial}: {args}")
            return ""
        try:
            res = subprocess.run(
                [self.adb_path, "-P", str(self.adb_port), "-s", self.serial, *args],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
        except subprocess.TimeoutExpired:
            raise ActionError("Phone không phản hồi (quá thời gian chờ)")
        except OSError as e:
            raise ActionError(f"Không chạy được adb: {e}")
        if res.returncode != 0:
            raise ActionError((res.stderr.strip() or res.stdout.strip() or f"adb lỗi {res.returncode}")[-400:])
        return res.stdout

    def _shell(self, *args: str, **kw) -> str:
        """Runs one shell command; every argument is quoted for the phone's shell."""
        return self._adb("shell", " ".join(shlex.quote(a) for a in args), **kw)

    def reboot(self):
        self._adb("reboot", changes=True)

    def open_settings(self):
        self._start("-a", "android.settings.SETTINGS")

    def _start(self, *args: str):
        out = self._shell("am", "start", *args, changes=True)
        if "Error" in out:
            raise ActionError(out.strip()[-300:])

    def launch_app(self, package: str):
        """Brings an app to the front the same way tapping its icon does."""
        out = self._shell("cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                          "-c", "android.intent.category.LAUNCHER", package)
        component = out.strip().splitlines()[-1].strip() if out.strip() else ""
        if not component.startswith(package + "/"):
            raise ActionError(f"Không tìm thấy màn hình khởi động của {package}")
        self._start("-n", component, "-a", "android.intent.action.MAIN",
                    "-c", "android.intent.category.LAUNCHER", "-f", "0x10200000")

    def press_home(self):
        self._shell("input", "keyevent", "3", changes=True)

    def press_app_switch(self):
        """Opens the phone's own multitasking screen."""
        self._shell("input", "keyevent", "187", changes=True)

    def list_tasks(self) -> List[PhoneTask]:
        home = self._shell("cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                           "-c", "android.intent.category.HOME").strip().splitlines()
        return parse_tasks(self._shell("dumpsys", "activity", "recents"), home[-1].split("/")[0] if home else "")

    def close_task(self, task: PhoneTask):
        """Closes an app like swiping it away; if the phone refuses, force-stops it. Checks that it is gone."""
        if self.dry_run:
            print(f"[DeviceActions] dry run {self.serial}: close {task}")
            return
        if task.stack_id is not None:
            try:
                self._shell("am", "stack", "remove", str(task.stack_id), changes=True)
            except ActionError as e:
                print(f"[DeviceActions] stack remove failed on {self.serial}: {e}")
            if self._task_gone(task):
                return
        self._shell("am", "force-stop", task.package, changes=True)
        if not self._task_gone(task) and self._shell_ok("pidof", task.package):
            raise ActionError(f"Phone không cho đóng {task.package}")

    def _task_gone(self, task: PhoneTask) -> bool:
        for _ in range(4):
            if all(t.task_id != task.task_id for t in self.list_tasks()):
                return True
            time.sleep(0.25)
        return False

    def _shell_ok(self, *args: str) -> bool:
        try:
            self._shell(*args)
            return True
        except ActionError:
            return False

    def recent_packages(self) -> List[str]:
        return parse_last_used(self._shell("dumpsys", "usagestats"))

    def install_apk(self, path: str):
        try:
            out = self._adb("install", "-r", path, timeout=900, changes=True)
        except ActionError as e:
            code = re.search(r"INSTALL_\w+", str(e))
            hint = INSTALL_ERRORS.get(code.group(0)) if code else None
            raise ActionError(f"{hint} [{code.group(0)}]" if hint else str(e))
        if "Failure" in out:
            raise ActionError(out.strip()[-300:])

    def list_dir(self, path: str) -> List[Tuple[str, bool]]:
        """(name, is_dir) for a phone folder: folders first, then files, newest first."""
        out = self._shell("ls", "-1ApLt", path.rstrip("/") + "/")
        names = [n for n in out.replace("\r", "").split("\n") if n]
        entries = [(n.rstrip("/"), n.endswith("/")) for n in names]
        return [e for e in entries if e[1]] + [e for e in entries if not e[1]]

    def import_file(self, local: str) -> str:
        """Copies a PC file or folder into the phone's Download folder; returns the name used there."""
        taken = [n for n, _ in self.list_dir(PHONE_IMPORT_DIR)]
        name = unique_name(os.path.basename(local), taken)
        self._adb("push", local, posixpath.join(PHONE_IMPORT_DIR, name), timeout=3600, changes=True)
        return name

    def refresh_media(self):
        """Makes imported photos/videos show up in the gallery. Best effort: needs Android 11+."""
        try:
            self._shell("content", "call", "--method", "scan_volume", "--uri", "content://media",
                        "--arg", "external_primary", timeout=60, changes=True)
        except ActionError as e:
            print(f"[DeviceActions] media scan failed on {self.serial}: {e}")

    def export_file(self, remote: str, local_dir: str) -> str:
        """Copies a phone file or folder to the PC without overwriting; returns the local path."""
        name = unique_name(windows_safe_name(posixpath.basename(remote.rstrip("/"))), os.listdir(local_dir))
        target = os.path.join(local_dir, name)
        self._adb("pull", remote, target, timeout=3600)
        return target
