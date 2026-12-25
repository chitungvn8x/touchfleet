# src/core/input_event_log.py
"""Optional JSONL log of every `input ...` command written to a device shell. Off by default.

Lets external tools know where and when the user clicked, since `input tap/swipe` is injected
by the system and never shows up in `getevent`.

To turn it on, set ATS_INPUT_LOG to a file path, or create ~/.android_touch_sync/input_events.jsonl.
ATS_INPUT_LOG=off keeps it off even if that file exists. Typed text is redacted unless
ATS_INPUT_LOG_TEXT=1 (it may contain passwords).
"""
import json
import os
import threading
import time
from pathlib import Path
from typing import Optional

MAX_BYTES = 20 * 1024 * 1024
_lock = threading.Lock()
_path: Optional[Path] = None
_disabled = False


def default_log_path() -> Path:
    return Path.home() / ".android_touch_sync" / "input_events.jsonl"


def _resolve() -> Optional[Path]:
    global _path, _disabled
    if _disabled:
        return None
    if _path is None:
        env = os.environ.get("ATS_INPUT_LOG", "").strip()
        if env.lower() in ("off", "0", "false", "none"):
            _disabled = True
            return None
        if not env and not default_log_path().exists():
            _disabled = True
            return None
        _path = Path(env) if env else default_log_path()
        try:
            _path.parent.mkdir(parents=True, exist_ok=True)
            if _path.exists() and _path.stat().st_size > MAX_BYTES:
                _path.replace(_path.with_suffix(".jsonl.old"))
        except OSError:
            pass
    return _path


def log_input_command(serial: str, cmd: str, width: int = 0, height: int = 0) -> None:
    """Record one shell command; never raises."""
    if not cmd.startswith("input "):
        return
    try:
        path = _resolve()
        if path is None:
            return
        if cmd.startswith("input text ") and os.environ.get("ATS_INPUT_LOG_TEXT") != "1":
            cmd = "input text <redacted>"
        rec = {"t": round(time.time(), 4), "serial": serial, "cmd": cmd,
               "w": int(width), "h": int(height)}
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with _lock:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        pass
