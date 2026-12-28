# tests/test_scrcpy_embed.py
import os
import time
import pytest
from unittest.mock import MagicMock, patch
from src.core import scrcpy_manager as sm
from src.core.scrcpy_manager import ScrcpyManager, ScrcpyInstance

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRCPY_PATH = os.path.join(ROOT_DIR, "third_party", "scrcpy", "scrcpy.exe")
ADB_PATH = os.path.join(ROOT_DIR, "third_party", "scrcpy", "adb.exe")

def test_port_staggering():
    sm = ScrcpyManager(SCRCPY_PATH, ADB_PATH)
    with patch("subprocess.Popen") as mock_popen:
        mock_popen.return_value = MagicMock(pid=1001, poll=lambda: None)
        sm.start_mirror("dev1", 12345)
        sm.start_mirror("dev2", 12346)
        sm.start_mirror("dev3", 12347)

    assert sm.instances["dev1"].port == 27184
    assert sm.instances["dev2"].port == 27186
    assert sm.instances["dev3"].port == 27188

def test_fail_fast_when_process_exits():
    sm = ScrcpyManager(SCRCPY_PATH, ADB_PATH)
    mock_proc = MagicMock()
    mock_proc.poll.return_value = 1
    mock_proc.communicate.return_value = ("", "ERROR: Device not found")

    with patch("subprocess.Popen", return_value=mock_proc):
        sm.start_mirror("R5TEST00001", 12345)
        # Should fail fast on first check
        res = sm.check_and_embed("R5TEST00001")
        assert res == "FAILED"
        err = sm.get_error("R5TEST00001")
        assert "Process exited with code 1" in err
        assert "Device not found" in err

def test_resize_window_safe_bounds():
    sm = ScrcpyManager(SCRCPY_PATH, ADB_PATH)
    mock_proc = MagicMock()
    mock_proc.poll.return_value = None

    inst = ScrcpyInstance("dev1", mock_proc, "title", 27184, 12345)
    inst.hwnd = 99999
    sm.instances["dev1"] = inst

    with patch("ctypes.windll.user32.IsWindow", return_value=True):
        with patch("ctypes.windll.user32.SetWindowPos") as mock_set_pos:
            # Pass 0x0 size
            sm.resize_window("dev1", 0, 0, 0, 0)
            mock_set_pos.assert_called_once()
            # Args: hwnd, HWND_TOP, x, y, cx, cy, flags
            args = mock_set_pos.call_args[0]
            assert args[4] == 32  # safe_w clamped to >= 32
            assert args[5] == 32  # safe_h clamped to >= 32


def test_video_is_a_child_window_before_it_is_docked():
    """Docking a top-level window would take the focus from the program in use."""
    manager = ScrcpyManager("scrcpy.exe", "adb.exe")
    inst = ScrcpyInstance("s1", MagicMock(), "t", 27183, 0x200)
    inst.hwnd = 0x100
    with patch("src.core.scrcpy_manager.user32") as u:
        u.GetWindowLongPtrW.return_value = sm.WS_POPUP | sm.WS_VISIBLE
        manager._attach(inst)
    calls = [c for c in u.mock_calls if c[0] in ("SetWindowLongPtrW", "SetParent")]
    assert calls[0][0] == "SetWindowLongPtrW" and calls[0][1][2] & sm.WS_CHILD
    assert calls[1][0] == "SetParent"


def test_video_windows_do_not_become_active_when_shown():
    assert ScrcpyManager("scrcpy.exe", "adb.exe")._environment(5037)["SDL_WINDOW_ACTIVATE_WHEN_SHOWN"] == "0"
