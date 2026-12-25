# tests/test_layout_and_visibility.py
import ctypes
import time
from ctypes import wintypes
from unittest.mock import MagicMock, patch

import pytest
from PySide6 import QtCore, QtWidgets

from src.core import scrcpy_manager as sm
from src.core.device_manager import AndroidDevice
from src.ui import phone_layout as pl
from src.ui.main_window import WMSZ_BOTTOM, MainWindow

WMSZ_RIGHT = 2
ASPECT = 1080 / 2280


@pytest.fixture(scope="module")
def qapp():
    yield QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def make_window(qapp):
    windows = []

    def _make(serials):
        win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
        win._user_stopped_views = True  # layout only, no mirrors
        win.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        devs = [AndroidDevice(s, "SM_G975", "p", 1080, 2280) for s in serials]
        win.device_manager.devices = {d.serial: d for d in devs}
        win.device_manager.discover_devices = lambda: devs
        win.show()
        win.refresh_devices(devices=devs)
        qapp.processEvents()
        qapp.processEvents()
        windows.append(win)
        return win

    yield _make
    for w in windows:
        w.close()


def rects(win):
    return {s: win.cards[s].geometry() for s in win.visible_serials()}


def assert_side_by_side(win):
    """No overlap, nothing cut off, and the video fully inside its card."""
    rs = list(rects(win).values())
    for i, a in enumerate(rs):
        assert win.phone_area.rect().contains(a)
        for b in rs[i + 1:]:
            assert not a.intersects(b)
    for s in win.visible_serials():
        card = win.cards[s]
        assert card.isVisible()
        assert card.rect().adjusted(6, 6, -6, -6).contains(card.container.geometry())
        assert card.container.width() / card.container.height() == pytest.approx(ASPECT, abs=0.02)


def assert_hugs(win):
    rs = rects(win).values()
    assert min(r.left() for r in rs) <= pl.MARGIN + 2
    assert win.phone_area.width() - max(r.right() + 1 for r in rs) <= pl.MARGIN + 3
    assert win.phone_area.height() - max(r.bottom() + 1 for r in rs) <= pl.MARGIN + 3


@pytest.mark.parametrize("n", [2, 3, 6, 10])
def test_phones_side_by_side_and_window_hugs(make_window, n):
    win = make_window([f"dev{i}" for i in range(n)])
    assert_side_by_side(win)
    assert_hugs(win)


def test_zoom_keeps_all_phones_visible(make_window):
    win = make_window([f"dev{i}" for i in range(6)])
    before = win.cards["dev1"].container.height()
    win.toggle_zoom("dev1")
    assert win.visible_serials() == [f"dev{i}" for i in range(6)]
    assert_side_by_side(win)
    zoomed, other = win.cards["dev1"].container.height(), win.cards["dev0"].container.height()
    # If the screen has no room for +30%, the zoomed phone is still 30% bigger than the others
    assert zoomed > before and zoomed >= other * 1.29

    win.toggle_zoom("dev2")  # moves the zoom
    assert win.cards["dev2"].container.height() > win.cards["dev1"].container.height()
    win.toggle_zoom("dev2")
    assert abs(win.cards["dev1"].container.height() - before) <= 2
    assert_hugs(win)


@pytest.mark.parametrize("n", [1, 3])
def test_default_size_leaves_room_for_full_zoom(make_window, n):
    win = make_window([f"dev{i}" for i in range(n)])
    before = win.cards["dev0"].container.height()
    win.toggle_zoom("dev0")
    assert win.cards["dev0"].container.height() == pytest.approx(1.3 * before, rel=0.02)


def test_zoom_ratio_shrinks_others_when_width_is_full():
    aspects = [ASPECT] * 6
    base = pl.fit_unit(aspects, 1, 1900, 1000)
    k = pl.zoom_ratio(aspects, 1, 0, base, 1900, 1000)
    u = pl.fit_unit(aspects, 1, 1900, 1000, 0, k)
    assert k * u == pytest.approx(1.3 * base, rel=0.01)
    assert u < base
    assert pl.place(aspects, 1, u, 0, k)[1] <= 1900


@pytest.mark.parametrize("edge", [WMSZ_RIGHT, WMSZ_BOTTOM])
def test_dragging_border_scales_phones_proportionally(make_window, qapp, edge):
    win = make_window(["a1", "a2"])
    before = win.cards["a1"].container.height()
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(int(win.winId())), ctypes.byref(r))
    if edge == WMSZ_RIGHT:
        r.right -= 120
    else:
        r.bottom -= 120
    w0, h0 = r.right - r.left, r.bottom - r.top
    win._constrain_drag(edge, r)
    # The dragged side follows the mouse, the other one is computed
    if edge == WMSZ_RIGHT:
        assert abs((r.right - r.left) - w0) <= 4 and r.bottom - r.top < h0
    else:
        assert abs((r.bottom - r.top) - h0) <= 4 and r.right - r.left < w0
    # Apply the rect the way Windows does while a border is dragged
    ctypes.windll.user32.SetWindowPos(
        ctypes.c_void_p(int(win.winId())), None, r.left, r.top, r.right - r.left, r.bottom - r.top, 0x0014
    )
    qapp.processEvents()
    assert win.cards["a1"].container.height() < before
    assert_side_by_side(win)
    assert_hugs(win)


def test_hide_show_never_hides_last(make_window):
    win = make_window(["a1", "a2", "a3"])
    w3 = win.width()
    win.cards["a1"].btn_hide.click()
    assert win.visible_serials() == ["a2", "a3"]
    assert not win.cards["a1"].isVisible() and win.width() < w3
    assert win.set_phone_hidden("a2", True)
    assert win.set_phone_hidden("a3", True) is False
    assert win.visible_serials() == ["a3"]
    win.show_all_phones()
    assert win.visible_serials() == ["a1", "a2", "a3"]


def test_hidden_phone_gets_no_mouse_or_keyboard(make_window):
    win = make_window(["a1", "a2"])
    win._sync_master_screen_rect()
    win.last_active_serial = "a2"
    win.set_phone_hidden("a2", True)
    assert "a2" not in win.mouse_capture.device_geometries
    assert win.last_active_serial is None


def test_connection_filter(make_window):
    win = make_window(["R58M", "192.168.1.9:5555", "emulator-5554"])
    win.type_chips["wifi"].click()
    assert win.visible_serials() == ["R58M", "emulator-5554"]
    win.type_chips["usb"].click()
    assert win.visible_serials() == ["emulator-5554"]
    win.type_chips["emulator"].click()  # would hide everything: refused, chip goes back
    assert win.visible_serials() == ["emulator-5554"]
    assert win.type_chips["emulator"].isChecked()
    win.set_phone_hidden("R58M", False)  # explicitly shown: its filter comes back on
    assert "R58M" in win.visible_serials() and win.type_chips["usb"].isChecked()


def test_unplugging_last_visible_phone_shows_the_rest(make_window, qapp):
    win = make_window(["a1", "a2"])
    win.set_phone_hidden("a2", True)
    rest = [win.device_manager.devices["a2"]]
    for _ in range(3):
        win.refresh_devices(devices=rest)
    assert win.visible_serials() == ["a2"]


@pytest.mark.parametrize("serial,product,expected", [
    ("R5TEST00001", "beyond2q", "usb"),
    ("192.168.1.10:5555", "d2s", "wifi"),
    ("adb-R58M-abc._adb-tls-connect._tcp", "d2s", "wifi"),
    ("emulator-5554", "sdk_gphone64", "emulator"),
    ("127.0.0.1:5555", "d2s", "emulator"),
])
def test_connection_type(serial, product, expected):
    assert AndroidDevice(serial, "m", product).connection_type == expected


def test_source_selector_sets_dispatcher_mode(make_window):
    win = make_window(["a1"])
    for i, mode in enumerate(("Both", "PC Mouse", "Physical Touch")):
        win.combo_input_mode.setCurrentIndex(i)
        assert win.dispatcher.input_mode == mode


def test_lock_unlock_only_that_phone(make_window):
    win = make_window(["a1", "a2", "a3"])
    win.cards["a2"].btn_lock.click()
    win.cards["a2"].btn_unlock.click()
    time.sleep(0.05)
    sent = {s: w.sent_commands for s, w in win.dispatcher.workers.items()}
    assert sent["a2"] == ["input keyevent 223", "input keyevent 224 && wm dismiss-keyguard"]
    assert sent["a1"] == [] and sent["a3"] == []


def test_never_embeds_before_window_is_visible():
    """Reparenting scrcpy before its first frame crashes it, however long the phone takes."""
    m = sm.ScrcpyManager("scrcpy.exe", "adb.exe")
    inst = sm.ScrcpyInstance("d", MagicMock(poll=lambda: None), "t", 1, 0)
    inst.start_time -= 10
    m.instances["d"] = inst
    with patch.object(m, "_attach") as attach, patch.object(m, "_find_hwnd", return_value=None) as find:
        assert m.check_and_embed("d") == "WAITING"
        attach.assert_not_called()
        find.return_value = 1234
        assert m.check_and_embed("d") == "WAITING"
        inst.visible_since -= 1
        assert m.check_and_embed("d") == "EMBEDDED"
        attach.assert_called_once()


def test_live_view_that_died_is_relaunched(make_window):
    win = make_window(["a1", "a2"])
    win.is_viewing = True
    for c in win.cards.values():
        c.set_embedded(True)
    with patch.object(win.scrcpy_manager, "verify_embed", side_effect=lambda s, c: "DEAD" if s == "a2" else "OK"), \
            patch.object(QtCore.QTimer, "singleShot"):
        win._check_views()
    assert win._launching_serials == {"a2"}
    assert win.cards["a2"].status == "STARTING..."
    win.is_viewing = False


def test_window_cannot_be_maximized_but_can_be_resized(make_window):
    win = make_window(["a1"])
    style = sm.user32.GetWindowLongPtrW(int(win.winId()), sm.GWL_STYLE)
    assert not style & sm.WS_MAXIMIZEBOX
    assert style & sm.WS_MINIMIZEBOX and style & sm.WS_THICKFRAME
