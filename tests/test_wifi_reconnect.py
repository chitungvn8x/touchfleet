# tests/test_wifi_reconnect.py
import json

import pytest
from PySide6 import QtWidgets

from src.core import device_manager
from src.core.device_manager import AndroidDevice
from src.core.wifi_reconnect import WifiReconnector, is_wifi_address
from src.ui.main_window import MainWindow

PHONE = "192.0.2.7:5555"
OTHER = "192.0.2.8:5555"


class FakeAdb:
    def __init__(self, states=None, reply="connected to {}"):
        self.states, self.reply, self.calls = states or {}, reply, []

    def __call__(self, *args):
        self.calls.append(args)
        if args == ("devices",):
            return "List of devices attached\n" + "".join(f"{s}\t{st}\n" for s, st in self.states.items())
        return self.reply.format(args[1]) if args[0] == "connect" else ""


@pytest.fixture
def make(tmp_path):
    def _make(adb=None, answers=True, known=()):
        connected = []
        rec = WifiReconnector("adb", str(tmp_path / "wifi_phones.json"), lambda: connected.append(1), known)
        rec._adb = adb or FakeAdb()
        rec._answers = lambda serial: answers
        rec.connected = connected
        return rec
    return _make


def run(rec, online):
    rec.update(online)
    if rec._worker:
        rec._worker.join(5)


@pytest.mark.parametrize("serial, expected", [
    (PHONE, True), ("127.0.0.1:5555", False), ("emulator-5554", False), ("R5TEST00001", False),
    ("adb-R5TEST-abc._adb-tls-connect._tcp", False), ("192.0.2.7:0", False),
])
def test_only_network_addresses_are_remembered(serial, expected):
    assert is_wifi_address(serial) is expected


def test_phone_is_remembered_and_connected_after_restart(make):
    run(make(), [PHONE, "R5TEST00001"])
    rec = make()  # the next start of the app
    assert rec.phones == {PHONE}
    run(rec, ["R5TEST00001"])
    assert ("connect", PHONE) in rec._adb.calls
    assert rec.connected == [1]


def test_nothing_happens_while_all_phones_are_online(make):
    rec = make()
    run(rec, [PHONE])
    run(rec, [PHONE])
    assert rec._worker is None and rec._adb.calls == []


def test_switched_off_phone_never_reaches_adb(make):
    rec = make(answers=False, known=[PHONE])
    run(rec, [])
    assert rec._adb.calls == [] and rec.connected == []


def test_dead_connection_is_dropped_first(make):
    rec = make(FakeAdb({PHONE: "offline"}), known=[PHONE])
    run(rec, [])
    assert rec._adb.calls == [("devices",), ("disconnect", PHONE), ("connect", PHONE)]


@pytest.mark.parametrize("adb", [FakeAdb({PHONE: "unauthorized"}), FakeAdb(reply="failed to connect to {}")])
def test_failure_waits_before_the_next_try(make, adb):
    rec = make(adb, known=[PHONE])
    run(rec, [])
    first = len(adb.calls)
    run(rec, [])
    assert len(adb.calls) == first and rec.connected == []
    rec._retry_at[PHONE] = 0
    run(rec, [])
    assert len(adb.calls) > first


def test_unauthorized_phone_is_not_asked_again(make):
    rec = make(FakeAdb({PHONE: "unauthorized"}), known=[PHONE])
    run(rec, [])
    assert rec._adb.calls == [("devices",)]


def test_can_be_turned_off_and_stays_off(make):
    make(known=[PHONE]).set_enabled(False)
    rec = make()
    run(rec, [OTHER])
    assert rec.enabled is False and rec._adb.calls == []
    assert rec.phones == {PHONE, OTHER}  # still remembered for when it is turned on again


def test_damaged_file_is_ignored(make, tmp_path):
    (tmp_path / "wifi_phones.json").write_text("{broken", encoding="utf-8")
    rec = make()
    run(rec, [PHONE])
    assert json.loads((tmp_path / "wifi_phones.json").read_text(encoding="utf-8"))["phones"] == [PHONE]


def test_real_probe_of_a_closed_port():
    assert WifiReconnector._answers("127.0.0.1:1") is False


@pytest.fixture(scope="module")
def qapp():
    yield QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_window_feeds_scans_and_offers_the_switch(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(device_manager, "default_device_names_path", lambda: str(tmp_path / "device_names.json"))
    win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=False)
    win.device_manager.discover_devices = lambda: []
    try:
        win._user_stopped_views = True
        monkeypatch.setattr(win, "refresh_devices", lambda devices: None)
        win.scanner.scan_completed.emit([AndroidDevice(PHONE, "SM", "p")])
        qapp.processEvents()
        assert win.wifi.phones == {PHONE}
        win._rebuild_phones_menu()
        switch = next(a for a in win.phones_menu.actions() if a.text() == "Tự nối lại phone Wi-Fi")
        assert switch.isChecked()
        switch.trigger()
        assert json.loads((tmp_path / "wifi_phones.json").read_text(encoding="utf-8")) == {
            "enabled": False, "phones": [PHONE]}
    finally:
        win.close()
    assert win.wifi._stopped
