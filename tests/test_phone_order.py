# tests/test_phone_order.py
import json

import pytest
from PySide6 import QtCore, QtTest, QtWidgets

from src.core import device_manager
from src.core.device_manager import AndroidDevice
from src.ui.main_window import MainWindow

Left, NoMod = QtCore.Qt.LeftButton, QtCore.Qt.NoModifier


@pytest.fixture(scope="module")
def qapp():
    yield QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def make_window(qapp, tmp_path, monkeypatch):
    """Like the real app with its saved files in tmp_path, but without views or Wi-Fi reconnects."""
    monkeypatch.setattr(device_manager, "default_device_names_path", lambda: str(tmp_path / "device_names.json"))
    windows = []

    def _make(serials, mock_mode=False):
        win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=mock_mode)
        win._user_stopped_views = True
        if win.wifi:
            win.wifi.enabled = False
        win.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        devs = [AndroidDevice(s, "SM_G975", "p", 1080, 2280) for s in serials]
        win.device_manager.discover_devices = lambda: devs
        win.show()
        win.refresh_devices(devices=devs)
        qapp.processEvents()
        windows.append(win)
        return win

    yield _make
    for w in windows:
        w.close()


def scan(win, serials, times=1):
    for _ in range(times):
        win.refresh_devices(devices=[AndroidDevice(s, "SM_G975", "p", 1080, 2280) for s in serials])


def on_screen(win):
    """Serials as the eye reads them: row by row, left to right."""
    return sorted(win.visible_serials(), key=lambda s: (win.cards[s].y(), win.cards[s].x()))


def drag(win, serial, to_global, release=True):
    title = win.cards[serial].lbl_title
    start = title.rect().center()
    QtTest.QTest.mousePress(title, Left, NoMod, start)
    for step in (0.5, 1.0):
        pos = title.mapFromGlobal(to_global)
        QtTest.QTest.mouseMove(title, start + (pos - start) * step)
    if release:
        QtTest.QTest.mouseRelease(title, Left, NoMod, title.mapFromGlobal(to_global))


def middle(win, serial):
    card = win.cards[serial]
    return card.mapToGlobal(card.rect().center())


def test_drop_on_another_phone_swaps_the_two(make_window):
    win = make_window("ABCD")
    places = {s: win.cards[s].pos() for s in "ABCD"}
    drag(win, "A", middle(win, "C"))
    assert on_screen(win) == list("CBAD")
    assert win.cards["A"].pos() == places["C"] and win.cards["C"].pos() == places["A"]


def test_order_is_kept_after_restart_whatever_order_phones_arrive_in(make_window):
    win = make_window("ABCD")
    win.swap_phones("A", "D")
    win.close()
    again = make_window("CA")  # the others connect later
    scan(again, "ABCD")
    assert on_screen(again) == list("DBCA")


def test_phone_that_was_away_gets_its_place_back(make_window):
    win = make_window("ABC")
    scan(win, "AC", times=3)
    assert on_screen(win) == list("AC")
    win.swap_phones("A", "C")
    scan(win, "ABCX")
    assert on_screen(win) == list("CBAX")


def test_marks_are_shown_while_dragging_and_removed_after(make_window):
    win = make_window("ABC")
    drag(win, "A", middle(win, "B"), release=False)
    assert [win.cards[s].property("drag") for s in "ABC"] == ["source", "target", ""]
    assert win._drag_hint.isVisible() and "⇄" in win._drag_hint.text()
    win._on_card_dropped("A", win.mapToGlobal(QtCore.QPoint(-500, -500)))
    assert not any(win.cards[s].property("drag") for s in "ABC") and win._drag_hint is None
    assert on_screen(win) == list("ABC")  # dropped outside every phone


def test_phone_unplugged_while_dragged(make_window):
    win = make_window("ABC")
    drag(win, "A", middle(win, "B"), release=False)
    scan(win, "BC", times=3)
    assert win._drag_hint is None and not win.cards["B"].property("drag")


def test_plain_click_and_press_below_the_title_do_not_drag(make_window):
    win = make_window("AB")
    moved = []
    win.cards["A"].drag_moved.connect(lambda *a: moved.append(a))
    QtTest.QTest.mouseClick(win.cards["A"].lbl_title, Left)
    card = win.cards["A"]
    QtTest.QTest.mousePress(card, Left, NoMod, QtCore.QPoint(2, card.height() - 3))
    QtTest.QTest.mouseMove(card, QtCore.QPoint(200, 10))
    QtTest.QTest.mouseRelease(card, Left)
    assert moved == [] and on_screen(win) == list("AB")


def test_hidden_phone_keeps_its_place(make_window):
    win = make_window("ABC")
    win.set_phone_hidden("B", True)
    drag(win, "A", middle(win, "C"))
    win.set_phone_hidden("B", False)
    assert on_screen(win) == list("CBA")


def test_mock_mode_and_damaged_file(make_window, tmp_path):
    f = tmp_path / "phone_order.json"
    f.write_text("{broken", encoding="utf-8")
    make_window("AB", mock_mode=True).swap_phones("A", "B")
    assert f.read_text(encoding="utf-8") == "{broken"
    make_window("AB")
    assert json.loads(f.read_text(encoding="utf-8")) == ["A", "B"]
