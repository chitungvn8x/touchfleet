# tests/test_phone_menu.py
import subprocess
import time
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore, QtWidgets

from src.core import device_actions as da
from src.core.input_capture import PCMouseCapture
from src.core.scrcpy_manager import AppInfo, parse_app_list
from tests.test_layout_and_visibility import make_window, qapp  # noqa: F401  (fixtures)

APPS = [AppInfo("Cài đặt", "com.android.settings", True), AppInfo("Zalo", "com.zing.zalo", False),
        AppInfo("Game X", "com.example.game", False)]


def wait_for(qapp, cond, sec=5):
    end = time.time() + sec
    while time.time() < end and not cond():
        qapp.processEvents()
        time.sleep(0.01)
    assert cond()


def fake_adb(stdout="", code=0, stderr=""):
    return patch.object(da.subprocess, "run", return_value=MagicMock(returncode=code, stdout=stdout, stderr=stderr))


def menu_for(win, serial, recent=("com.example.game", "com.android.settings", "com.sec.launcher")):
    with patch.object(win.scrcpy_manager, "list_apps", return_value=APPS), \
            patch.object(da.DeviceActions, "recent_packages", return_value=list(recent)):
        menu = win.build_phone_menu(serial)
        app_menu = next(a.menu() for a in menu.actions() if a.menu())
        wait_for(QtWidgets.QApplication.instance(), lambda: len(app_menu.actions()) > 1)
    return menu, app_menu


def test_parse_app_list_with_long_name():
    text = ("[server] INFO: List of apps:\n * Cài đặt                        com.android.settings\n"
            " - Game X                    com.example.game\n"
            " - A very very very very long application name\n                                  com.long.app\n")
    assert parse_app_list(text) == [
        AppInfo("Cài đặt", "com.android.settings", True), AppInfo("Game X", "com.example.game", False),
        AppInfo("A very very very very long application name", "com.long.app", False)]


def test_parse_last_used_sorts_and_drops_never_used():
    line = 'package={} totalTimeUsed="1" lastTimeUsed="{}" x\n'
    text = (line.format("a", "2026-12-25 08:00:00") + line.format("b", "2026-12-25 09:00:00")
            + line.format("never", "1970-01-01 08:00:00") + line.format("a", "2026-12-25 10:00:00"))
    text += 'package=bg totalTimeUsed="00:00" lastTimeUsed="2026-12-25 11:00:00" x\n'
    assert da.parse_last_used(text) == ["a", "b"]


def test_names_are_safe_and_unique():
    assert da.unique_name("a.txt", ["A.txt", "a (1).txt"]) == "a (2).txt"
    assert da.unique_name("b.txt", ["a.txt"]) == "b.txt"
    assert da.windows_safe_name("Ảnh 10:30?.png") == "Ảnh 10_30_.png"


def test_commands_target_one_phone_and_quote_paths():
    act = da.DeviceActions("adb", "S1", 5038)
    with fake_adb("DCIM/\nit's.txt\n") as run:
        assert act.list_dir("/sdcard/My Dir's") == [("DCIM", True), ("it's.txt", False)]
    cmd = run.call_args[0][0]
    assert cmd[:6] == ["adb", "-P", "5038", "-s", "S1", "shell"]
    assert cmd[6] == """ls -1ApLt '/sdcard/My Dir'"'"'s/'"""


def test_errors_are_readable():
    act = da.DeviceActions("adb", "S1")
    with fake_adb(code=1, stderr="adb: failed: Failure [INSTALL_FAILED_VERSION_DOWNGRADE: x]"):
        with pytest.raises(da.ActionError, match="bản mới hơn"):
            act.install_apk("a.apk")
    with patch.object(da.subprocess, "run", side_effect=subprocess.TimeoutExpired("adb", 1)):
        with pytest.raises(da.ActionError, match="không phản hồi"):
            act.reboot()


def test_dry_run_sends_nothing():
    act = da.DeviceActions("adb", "S1", dry_run=True)
    with fake_adb() as run:
        act.reboot()
        act.open_settings()
        act.install_apk("a.apk")
    run.assert_not_called()


def test_import_and_export_never_overwrite():
    import os
    import tempfile
    act = da.DeviceActions("adb", "S1")
    with patch.object(act, "list_dir", return_value=[("a.txt", False)]), patch.object(act, "_adb") as adb:
        assert act.import_file("C:/x/a.txt") == "a (1).txt"
        assert adb.call_args[0] == ("push", "C:/x/a.txt", "/sdcard/Download/a (1).txt")
    with tempfile.TemporaryDirectory() as d, patch.object(act, "_adb") as adb:
        open(os.path.join(d, "b.txt"), "w").close()
        assert act.export_file("/sdcard/b.txt", d) == os.path.join(d, "b (1).txt")


def test_menu_has_every_entry(make_window):
    win = make_window(["a1", "a2"])
    menu, apps = menu_for(win, "a1")
    texts = [a.text() for a in menu.actions() if a.text()]
    assert texts == ["Mở màn hình lớn", "Hiển thị màn hình", "Chỉ xem", "Đa nhiệm…", "Ứng dụng gần nhất", "Cài đặt APK…", "Nhập tệp…",
                     "Xuất tệp…", "Đổi tên…", "Mở cài đặt", "Khởi động lại…"]
    # Recent first (launcher is not an app), then "Xem thêm" with user-installed apps only
    assert [a.text() for a in apps.actions() if a.text()] == ["Game X", "Cài đặt", "Xem thêm"]
    more = apps.actions()[-1].menu()
    assert [a.text() for a in more.actions()] == ["Game X", "Zalo"]


@pytest.mark.parametrize("answer,expected", [("Hủy", 0), ("Khởi động lại", 1), (None, 0)])
def test_reboot_needs_confirmation(make_window, qapp, answer, expected):
    win = make_window(["a1"])

    defaults = []

    def respond():
        # An exception here would leave the modal box open forever, so check after it has closed
        box = QtWidgets.QApplication.activeModalWidget()
        if not isinstance(box, QtWidgets.QMessageBox):
            return  # not on screen yet: the timer tries again
        timer.stop()
        defaults.append(box.defaultButton().text() if box.defaultButton() else None)
        button = next((b for b in box.buttons() if b.text() == answer), None)
        button.click() if button else box.reject()

    timer = QtCore.QTimer()
    timer.timeout.connect(respond)
    with patch.object(da.DeviceActions, "reboot") as reboot:
        timer.start(50)
        win.reboot_phone("a1")
        timer.stop()
        for _ in range(20):
            qapp.processEvents()
            time.sleep(0.01)
    assert defaults == ["Hủy"]
    assert reboot.call_count == expected


def test_view_off_only_stops_that_view(make_window):
    win = make_window(["a1", "a2"])
    win.is_viewing = True
    win._sync_master_screen_rect()
    with patch.object(win.scrcpy_manager, "stop_mirror") as stop, patch.object(QtCore.QTimer, "singleShot"):
        win.set_view_on("a1", False)
        stop.assert_called_once_with("a1")
        win.refresh_devices(devices=list(win.device_manager.devices.values()))
        win._check_views()
        assert win._launching_serials == {"a2"}  # a1 is not restarted behind the user's back
        win._sync_master_screen_rect()
        assert "a1" not in win.mouse_capture.device_geometries
        assert win.dispatcher.workers["a1"].sent_commands == []  # the phone's own screen is untouched
        win.set_view_on("a1", True)
        assert "a1" in win._launching_serials
    win.is_viewing = False


def test_failed_file_does_not_stop_the_rest(make_window, qapp):
    win = make_window(["a1"])
    done = []

    def func(p):
        if p == "bad":
            raise da.ActionError("hỏng")
        done.append(p)

    win._run_files("a1", "Nhập", ["x", "bad", "y"], func)
    wait_for(qapp, lambda: any(isinstance(w, QtWidgets.QMessageBox) and w.isVisible() for w in qapp.topLevelWidgets()))
    box = next(w for w in qapp.topLevelWidgets() if isinstance(w, QtWidgets.QMessageBox) and w.isVisible())
    assert done == ["x", "y"] and "2/3" in box.text() and "bad: hỏng" in box.text()
    box.close()


def test_right_click_is_reported_and_clicks_are_blocked_while_menu_open():
    from src.core import input_capture as ic
    got, taps, blocked = [], [], [False]
    cap = PCMouseCapture(lambda *a: taps.append(a))
    cap.on_context, cap.is_blocked = got.append, lambda: blocked[0]
    cap.update_device_geometry("p", 0, 0, 100, 200, 1080, 2160)
    with patch.object(ic, "user32") as u:
        u.CallNextHookEx.return_value = 0
        cap.start()
        ev = ic.MSLLHOOKSTRUCT()
        ev.pt.x, ev.pt.y = 50, 50
        import ctypes

        def send(msg):
            cap.c_proc(0, msg, ctypes.pointer(ev))

        send(ic.WM_RBUTTONDOWN), send(ic.WM_RBUTTONUP)
        assert got == ["p"] and taps == []
        blocked[0] = True
        send(ic.WM_LBUTTONDOWN), send(ic.WM_LBUTTONUP)
        assert taps == []
        blocked[0] = False
        send(ic.WM_LBUTTONDOWN), send(ic.WM_LBUTTONUP)
        assert len(taps) == 1
        cap.hook = None
