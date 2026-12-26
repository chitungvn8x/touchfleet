# tests/test_pinch_and_view_only.py
import math
import socket
import struct
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from src.core import pinch
from src.core.device_manager import DeviceManager
from tests.test_layout_and_visibility import make_window, qapp  # noqa: F401  (fixtures)
from tests.test_phone_menu import menu_for


def sent(win, serial):
    time.sleep(0.05)  # the worker thread empties its queue
    return win.dispatcher.workers[serial].sent_commands


# --- Pinch ------------------------------------------------------------------------------

@pytest.mark.parametrize("w,h", [(1080, 2280), (2280, 1080), (720, 1280)])
def test_path_moves_both_fingers_and_stays_on_screen(w, h):
    gaps = [math.dist(a, b) for a, b in pinch.pinch_path(w, h, True)]
    assert gaps == sorted(gaps) and gaps[-1] > 1.3 * gaps[0]
    assert pinch.pinch_path(w, h, False)[0] == pinch.pinch_path(w, h, True)[-1]
    for a, b in pinch.pinch_path(w, h, True):
        assert all(0 < x < w and 0 < y < h for x, y in (a, b))
        assert ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) == (w / 2, h / 2)


def test_touch_message_matches_scrcpy_protocol():
    msg = pinch.touch_message(pinch.MOVE, 1, (100, 200), (1080, 2280))
    assert len(msg) == 32
    assert struct.unpack(">BBqiiHHHii", msg) == (2, 2, 1, 100, 200, 1080, 2280, 0xFFFF, 0, 0)


def test_screen_size_follows_rotation():
    text = "  init=1080x2280 420dpi cur=2280x1080 app=2148x1080 rng=1080x1008-2148x2076"
    assert pinch.parse_screen_size(text) == (2280, 1080)
    assert pinch.parse_screen_size("nothing") is None


def test_channel_connects_once_sends_both_fingers_and_closes():
    """Runs the real channel against a fake phone: a local socket standing in for the adb tunnel."""
    listener = socket.create_server(("127.0.0.1", 0))
    received, closed = bytearray(), threading.Event()

    def phone():
        first, _ = listener.accept()  # adb accepts before the server is ready, then drops the connection
        first.close()
        conn, _ = listener.accept()
        conn.sendall(b"\0")
        while data := conn.recv(4096):
            received.extend(data)
        closed.set()

    threading.Thread(target=phone, daemon=True).start()
    calls, errors = [], []

    def adb(self, *args):
        calls.append(args)
        if args[0] == "shell":
            return "cur=1080x2280"
        return str(listener.getsockname()[1]) if args[:2] == ("forward", "tcp:0") else ""

    server = MagicMock()
    server.poll.return_value = None
    with patch.object(pinch.PinchChannel, "_adb", adb), patch.object(pinch, "server_version", return_value="5.0.1"), \
            patch.object(pinch.subprocess, "Popen", return_value=server) as popen:
        ch = pinch.PinchChannel("x/scrcpy.exe", "adb", "S1", 5038, lambda s, e: errors.append(e))
        ch.pinch(True)
        ch.pinch(False)
        one = 32 * 2 * (pinch.STEPS + 2)
        end = time.time() + 10
        while len(received) < 2 * one and time.time() < end:
            time.sleep(0.02)
        ch.stop()
        assert closed.wait(5)
    listener.close()
    assert errors == []
    assert popen.call_count == 1  # the second pinch reuses the connection
    assert popen.call_args[0][0][:5] == ["adb", "-P", "5038", "-s", "S1"]
    assert sum(c[:2] == ("forward", "--remove") for c in calls) == 1
    events = [struct.unpack(">BBqiiHHHii", received[i:i + 32])[1:3] for i in range(0, len(received), 32)]
    gesture = [(0, 0), (0, 1)] + [(2, 0), (2, 1)] * pinch.STEPS + [(1, 0), (1, 1)]
    assert events == gesture * 2


def test_channel_reports_errors_and_survives():
    errors = []
    with patch.object(pinch.PinchChannel, "_adb", side_effect=RuntimeError("device offline")):
        ch = pinch.PinchChannel("x/scrcpy.exe", "adb", "S1", 5037, lambda s, e: errors.append((s, e)))
        for n in (1, 2):
            ch.pinch(True)
            end = time.time() + 5
            while len(errors) < n and time.time() < end:
                time.sleep(0.01)
        ch.stop()
    assert errors == [("S1", "device offline")] * 2


def test_zoom_buttons_follow_sync(make_window):
    win = make_window(["a1", "a2", "a3"])
    win._select_master("a1")
    win.dispatcher.set_slave("a2", True)
    win.mock_mode = False
    try:
        with patch.object(win.pinch_manager, "pinch") as p:
            win.cards["a1"].btn_pinch_in.click()
            assert [c.args[:2] for c in p.call_args_list] == [("a1", True)]
            p.reset_mock()
            win.dispatcher.set_sync(True)
            win.cards["a1"].btn_pinch_out.click()
            assert [c.args[:2] for c in p.call_args_list] == [("a1", False), ("a2", False)]
            p.reset_mock()
            win.dispatcher.view_only.add("a2")
            win.cards["a1"].btn_pinch_in.click()
            assert [c.args[0] for c in p.call_args_list] == ["a1"]
    finally:
        win.mock_mode = True


def test_failed_zoom_is_shown_on_the_phone(make_window, qapp):
    win = make_window(["a1"])
    win.pinch_failed.emit("a1", "device offline")
    qapp.processEvents()
    assert "device offline" in win._toasts["a1"].text()


# --- View only --------------------------------------------------------------------------

def test_view_only_blocks_pc_input_until_unlocked(make_window, qapp):
    win = make_window(["a1", "a2"])
    win.last_active_serial = "a1"
    win.cards["a2"].btn_view_only.click()
    for gesture in ("tap", "longpress", "swipe"):
        win._on_pc_gesture("a2", gesture, .5, .5, .6, .6, 600)
    win._on_pc_key_event("text", "x")  # after clicking a2, typing must not fall through to a1
    win._on_pc_key_event("keyevent", 66)
    win._on_pc_key_event("keycombo", (113, 29))
    qapp.processEvents()
    assert sent(win, "a2") == [] and sent(win, "a1") == []
    assert "chỉ xem" in win._toasts["a2"].text()
    win._on_pc_gesture("a1", "tap", .5, .5, .5, .5, 50)
    assert len(sent(win, "a1")) == 1  # other phones are not affected
    win.cards["a2"].btn_view_only.click()
    win._on_pc_gesture("a2", "tap", .5, .5, .5, .5, 50)
    assert len(sent(win, "a2")) == 1


def test_view_only_and_sync(make_window):
    win = make_window(["a1", "a2", "a3"])
    win._select_master("a1")
    d = win.dispatcher
    d.set_sync(True)
    for s in ("a2", "a3"):
        d.set_slave(s, True)
    win.set_view_only(["a2"], True)
    win._on_pc_gesture("a1", "tap", .5, .5, .5, .5, 50)
    d.dispatch_tap("a1", .5, .5, "Physical Touch")
    assert (len(sent(win, "a1")), len(sent(win, "a2")), len(sent(win, "a3"))) == (1, 0, 2)
    # Locked Master: the PC reaches nobody through it, a finger on the real phone still syncs
    win.set_view_only(["a1"], True)
    win._on_pc_gesture("a1", "tap", .5, .5, .5, .5, 50)
    assert len(sent(win, "a3")) == 2
    d.dispatch_tap("a1", .5, .5, "Physical Touch")
    assert (len(sent(win, "a1")), len(sent(win, "a3"))) == (1, 3)


def test_view_only_disables_controls_that_change_the_phone(make_window):
    win = make_window(["a1", "a2"])
    win.set_view_only(win.cards, True)
    card = win.cards["a1"]
    assert card.lbl_title.text().endswith("[Chỉ xem]")
    for btn in (card.btn_pinch_in, card.btn_pinch_out, card.btn_tasks, card.btn_lock, card.btn_unlock):
        assert not btn.isEnabled()
    for btn in (card.btn_hide, card.btn_zoom, card.btn_view_only):
        assert btn.isEnabled()
    menu = win.build_phone_menu("a1")
    off = [a.text() for a in menu.actions() if a.text() and not a.isEnabled()]
    assert off == ["Đa nhiệm…", "Ứng dụng gần nhất", "Cài đặt APK…", "Nhập tệp…", "Mở cài đặt", "Khởi động lại…"]
    win.set_view_only(win.cards, False)
    assert card.btn_tasks.isEnabled() and "[" not in card.lbl_title.text()
    menu, _ = menu_for(win, "a1")
    assert all(a.isEnabled() for a in menu.actions() if a.text())


def test_view_only_is_remembered(tmp_path):
    names = str(tmp_path / "sub" / "device_names.json")
    assert DeviceManager("adb", names_file=names).load_view_only() == set()
    DeviceManager("adb", names_file=names).save_view_only({"b", "a"})
    assert DeviceManager("adb", names_file=names).load_view_only() == {"a", "b"}
