# tests/test_ghost_click_prevention.py
import ctypes
import pytest
from unittest.mock import MagicMock, patch
from PySide6 import QtWidgets
from src.core.input_capture import PCMouseCapture, POINT, MSLLHOOKSTRUCT
from src.core.device_manager import AndroidDevice
from src.ui.main_window import MainWindow

def test_clear_geometries():
    captured = []
    pmc = PCMouseCapture(lambda *args: captured.append(args))
    pmc.update_device_geometry("dev1", 100, 100, 200, 400, 1080, 2400)
    pmc.is_tracking = True
    pmc.tracking_serial = "dev1"

    assert len(pmc.device_geometries) == 1
    pmc.clear_geometries()
    assert len(pmc.device_geometries) == 0
    assert pmc.is_tracking is False
    assert pmc.tracking_serial is None

def test_window_under_cursor_filtering():
    """
    Verifies that when root_hwnd is configured, clicks over other application windows
    (e.g. Chrome, Word, Desktop) are ignored and do NOT trigger gestures on the phones.
    """
    captured = []
    pmc = PCMouseCapture(lambda *args: captured.append(args))
    ROOT_HWND = 0x12345
    pmc.set_root_hwnd(ROOT_HWND)
    pmc.update_device_geometry("phone_1", 100, 100, 300, 500, 1080, 2400)

    # Mock user32 APIs
    with patch("src.core.input_capture.user32") as mock_user32:
        mock_user32.IsIconic.return_value = False
        mock_user32.IsWindowVisible.return_value = True

        # Case 1: Cursor is over another application (hwnd = 0x99999)
        mock_user32.WindowFromPoint.return_value = 0x99999
        mock_user32.GetAncestor.return_value = 0x99999
        mock_user32.CallNextHookEx.return_value = 0

        # Simulate start() hook logic
        pmc.start()
        c_proc = pmc.c_proc

        event = MSLLHOOKSTRUCT()
        event.pt = POINT(150, 150)
        lparam = ctypes.pointer(event)

        WM_LBUTTONDOWN = 0x0201
        res = c_proc(0, WM_LBUTTONDOWN, lparam)

        # Should NOT start tracking because the window under cursor belongs to another app!
        assert pmc.is_tracking is False
        assert len(captured) == 0

        # Case 2: Cursor is over our own window (hwnd = ROOT_HWND)
        mock_user32.WindowFromPoint.return_value = ROOT_HWND
        mock_user32.GetAncestor.return_value = ROOT_HWND

        res = c_proc(0, WM_LBUTTONDOWN, lparam)
        assert pmc.is_tracking is True
        assert pmc.tracking_serial == "phone_1"

        pmc.stop()

def test_ignored_when_window_minimized():
    """
    Verifies that when tool window is minimized (IsIconic == True),
    mouse events are ignored completely.
    """
    captured = []
    pmc = PCMouseCapture(lambda *args: captured.append(args))
    ROOT_HWND = 0x12345
    pmc.set_root_hwnd(ROOT_HWND)
    pmc.update_device_geometry("phone_1", 100, 100, 300, 500, 1080, 2400)

    with patch("src.core.input_capture.user32") as mock_user32:
        mock_user32.IsIconic.return_value = True  # Minimized!
        mock_user32.IsWindowVisible.return_value = True
        mock_user32.CallNextHookEx.return_value = 0

        pmc.start()
        c_proc = pmc.c_proc

        event = MSLLHOOKSTRUCT()
        event.pt = POINT(150, 150)
        lparam = ctypes.pointer(event)

        WM_LBUTTONDOWN = 0x0201
        res = c_proc(0, WM_LBUTTONDOWN, lparam)

        assert pmc.is_tracking is False
        assert len(captured) == 0
        pmc.stop()

def test_main_window_clears_geometries_when_minimized():
    """
    Verifies MainWindow._sync_master_screen_rect clears geometries if minimized or not visible.
    """
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
    mock_devs = [AndroidDevice("dev_0", "SM_G975", 1080, 2280, 0, 0, 4095, 0, 4095)]
    win.device_manager.devices = {d.serial: d for d in mock_devs}
    win.device_manager.discover_devices = lambda: mock_devs
    win.refresh_devices()

    # Simulate populate geometries
    win.mouse_capture.update_device_geometry("dev_0", 100, 100, 200, 400, 1080, 2400)
    assert len(win.mouse_capture.device_geometries) == 1

    # When minimized:
    with patch.object(win, "isMinimized", return_value=True):
        win._sync_master_screen_rect()
        assert len(win.mouse_capture.device_geometries) == 0

    win.close()


@pytest.mark.parametrize("ours, blocked, expected", [(True, False, 1), (False, False, 0), (True, True, 0)])
def test_press_on_our_window_asks_to_come_to_front(ours, blocked, expected):
    presses = []
    pmc = PCMouseCapture(lambda *args: None)
    pmc.on_press = lambda: presses.append(1)
    pmc.is_blocked = lambda: blocked
    pmc.set_root_hwnd(0x12345)
    pmc.update_device_geometry("phone_1", 100, 100, 300, 500, 1080, 2400)
    with patch("src.core.input_capture.user32") as mock_user32:
        mock_user32.IsIconic.return_value = False
        mock_user32.IsWindowVisible.return_value = True
        hwnd = 0x12345 if ours else 0x99999
        mock_user32.WindowFromPoint.return_value = hwnd
        mock_user32.GetAncestor.return_value = hwnd
        mock_user32.CallNextHookEx.return_value = 0
        pmc.start()
        event = MSLLHOOKSTRUCT()
        event.pt = POINT(150, 150)
        pmc.c_proc(0, 0x0201, ctypes.pointer(event))
        pmc.c_proc(0, 0x0200, ctypes.pointer(event))  # moving the mouse asks for nothing
    assert len(presses) == expected
