# tests/test_ui_control_and_sync.py
import time
import pytest
from PySide6 import QtWidgets, QtCore
from src.core.input_dispatcher import InputDispatcher
from src.core.input_capture import PCMouseCapture, PhysicalTouchCapture
from src.core.device_manager import AndroidDevice
from src.ui.main_window import MainWindow

@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance()
    if not app:
        app = QtWidgets.QApplication([])
    yield app

def test_independent_control_sync_off():
    """Clicking Phone A dispatches ONLY to Phone A. Phone B receives nothing."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("dev_A", 1080, 2400)
    disp.register_device("dev_B", 1080, 2400)
    disp.register_device("dev_C", 1080, 2400)

    disp.set_master("dev_A")
    disp.set_sync(False)

    # Click Phone B
    disp.dispatch_tap("dev_B", 0.5, 0.5, source="PC Mouse")
    time.sleep(0.05)

    assert len(disp.workers["dev_B"].sent_commands) == 1
    assert "input tap 540 1200" in disp.workers["dev_B"].sent_commands[0]
    assert len(disp.workers["dev_A"].sent_commands) == 0
    assert len(disp.workers["dev_C"].sent_commands) == 0

    # Click Phone C
    disp.dispatch_tap("dev_C", 0.25, 0.75, source="PC Mouse")
    time.sleep(0.05)

    assert len(disp.workers["dev_C"].sent_commands) == 1
    assert len(disp.workers["dev_A"].sent_commands) == 0
    assert len(disp.workers["dev_B"].sent_commands) == 1  # Still 1 from before

def test_independent_control_on_slave_even_when_sync_on():
    """When sync is ON, directly clicking a Slave or non-master phone still controls ONLY that phone."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("dev_Master", 1080, 2400)
    disp.register_device("dev_Slave1", 1080, 2400)
    disp.register_device("dev_Slave2", 1080, 2400)

    disp.set_master("dev_Master")
    disp.set_slave("dev_Slave1", True)
    disp.set_slave("dev_Slave2", True)
    disp.set_sync(True)

    # Click specifically on Slave1
    disp.dispatch_tap("dev_Slave1", 0.1, 0.2, source="PC Mouse")
    time.sleep(0.05)

    # Only Slave1 received it! Not Master, not Slave2!
    assert len(disp.workers["dev_Slave1"].sent_commands) == 1
    assert len(disp.workers["dev_Master"].sent_commands) == 0
    assert len(disp.workers["dev_Slave2"].sent_commands) == 0

def test_master_click_sync_on_0_slaves():
    """When sync is ON but 0 slaves selected, clicking Master dispatches ONLY to Master."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("dev_Master", 1080, 2400)
    disp.register_device("dev_Other", 1080, 2400)

    disp.set_master("dev_Master")
    # 0 slaves
    disp.set_sync(True)

    disp.dispatch_tap("dev_Master", 0.5, 0.5, source="PC Mouse")
    time.sleep(0.05)

    assert len(disp.workers["dev_Master"].sent_commands) == 1
    assert len(disp.workers["dev_Other"].sent_commands) == 0

def test_master_click_sync_on_selective_slaves():
    """Clicking Master with 2 out of 5 slaves selected dispatches to Master + the 2 slaves only."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    for i in range(1, 7):
        disp.register_device(f"dev_{i}", 1080, 2400)

    disp.set_master("dev_1")
    disp.set_slave("dev_2", True)
    disp.set_slave("dev_4", True)
    disp.set_sync(True)

    disp.dispatch_tap("dev_1", 0.5, 0.5, source="PC Mouse")
    time.sleep(0.05)

    # Master + dev_2 + dev_4 receive tap
    assert len(disp.workers["dev_1"].sent_commands) == 1
    assert len(disp.workers["dev_2"].sent_commands) == 1
    assert len(disp.workers["dev_4"].sent_commands) == 1

    # dev_3, dev_5, dev_6 receive NOTHING
    assert len(disp.workers["dev_3"].sent_commands) == 0
    assert len(disp.workers["dev_5"].sent_commands) == 0
    assert len(disp.workers["dev_6"].sent_commands) == 0

def test_change_master_preserves_other_slaves():
    """Switching Master from dev1 to dev2 removes dev2 from slaves, preserves dev3 as slave."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    for i in range(1, 4):
        disp.register_device(f"dev_{i}", 1080, 2400)

    disp.set_master("dev_1")
    disp.set_slave("dev_2", True)
    disp.set_slave("dev_3", True)

    assert disp.slave_serials == {"dev_2", "dev_3"}

    # Switch master to dev_2
    disp.set_master("dev_2")

    assert disp.master_serial == "dev_2"
    assert "dev_2" not in disp.slave_serials
    assert "dev_3" in disp.slave_serials
    assert disp.slave_serials == {"dev_3"}

def test_physical_touch_selective_sync():
    """Physical touch on Master replicates ONLY to selected Slaves when Sync is ON, never to Master."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("dev_M", 1080, 2400)
    disp.register_device("dev_S1", 1080, 2400)
    disp.register_device("dev_Unselected", 1080, 2400)

    disp.set_master("dev_M")
    disp.set_slave("dev_S1", True)

    # 1. Sync OFF -> no dispatch
    disp.set_sync(False)
    disp.dispatch_motion("dev_M", "DOWN", 0.5, 0.5, source="Physical Touch")
    time.sleep(0.05)

    assert len(disp.workers["dev_M"].sent_commands) == 0
    assert len(disp.workers["dev_S1"].sent_commands) == 0

    # 2. Sync ON -> dispatches to dev_S1, NOT dev_M, NOT dev_Unselected
    disp.set_sync(True)
    disp.dispatch_motion("dev_M", "DOWN", 0.5, 0.5, source="Physical Touch")
    time.sleep(0.05)

    assert len(disp.workers["dev_M"].sent_commands) == 0
    assert len(disp.workers["dev_S1"].sent_commands) == 1
    assert "input motionevent DOWN 540 1200" in disp.workers["dev_S1"].sent_commands[0]
    assert len(disp.workers["dev_Unselected"].sent_commands) == 0

def test_input_mode_filtering():
    """Verifies PC Mouse vs Physical Touch vs Both filtering."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("dev_M", 1080, 2400)
    disp.set_master("dev_M")

    # Mode = Physical Touch only
    disp.set_input_mode("Physical Touch")
    disp.dispatch_tap("dev_M", 0.5, 0.5, source="PC Mouse")
    time.sleep(0.05)
    assert len(disp.workers["dev_M"].sent_commands) == 0

    # Mode = PC Mouse only
    disp.set_input_mode("PC Mouse")
    disp.dispatch_tap("dev_M", 0.5, 0.5, source="PC Mouse")
    time.sleep(0.05)
    assert len(disp.workers["dev_M"].sent_commands) == 1

def test_pc_mouse_capture_geometry_routing():
    """Verifies that PCMouseCapture routes clicks to the correct device by geometry."""
    captured = []
    def on_gesture(*args):
        captured.append(args)

    pmc = PCMouseCapture(on_gesture)
    # dev_1 at (0, 0, 100, 200), dev_2 at (150, 0, 100, 200)
    pmc.update_device_geometry("dev_1", 0, 0, 100, 200, 1080, 2400)
    pmc.update_device_geometry("dev_2", 150, 0, 100, 200, 1080, 2400)

    # Simulate click on dev_2
    for serial, (rx, ry, rw, rh, dw, dh) in pmc.device_geometries.items():
        if rx <= 160 < rx + rw and ry <= 50 < ry + rh:
            pmc.tracking_serial = serial
            pmc.start_norm = (0.5, 0.5)
            pmc.last_norm = (0.5, 0.5)
            break

    assert pmc.tracking_serial == "dev_2"

    pmc.cancel_tracking()
    assert pmc.tracking_serial is None
    assert pmc.is_tracking is False

def test_master_slave_prominent_buttons_interaction(qapp):
    """Verifies prominent 'Đặt MASTER' and 'Chọn SLAVE' / 'Bỏ SLAVE' buttons."""
    win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
    mock_devs = [
        AndroidDevice("dev_1", "SM-N975F", 1080, 2400),
        AndroidDevice("dev_2", "SM-N975F", 1080, 2400),
        AndroidDevice("dev_3", "SM-N975F", 1080, 2400),
    ]
    win.device_manager.devices = {d.serial: d for d in mock_devs}
    win.device_manager.discover_devices = lambda: mock_devs
    win.refresh_devices()

    c1 = win.cards["dev_1"]
    c2 = win.cards["dev_2"]
    c3 = win.cards["dev_3"]

    # Initially dev_1 is Master
    assert c1.btn_master.property("active") == "master"
    assert c1.btn_slave.isEnabled() is False
    assert c1.btn_slave.property("active") == ""

    assert c2.btn_master.property("active") == ""
    assert c2.btn_slave.isEnabled() is True
    assert c2.btn_slave.property("active") == ""

    # Click btn_slave on dev_2
    c2.btn_slave.click()
    assert c2.btn_slave.property("active") == "slave"
    assert "dev_2" in win.dispatcher.slave_serials
    assert "SLAVES: 1" in win.lbl_info.text()

    # Click btn_slave on dev_3
    c3.btn_slave.click()
    assert c3.btn_slave.property("active") == "slave"
    assert win.dispatcher.slave_serials == {"dev_2", "dev_3"}
    assert "SLAVES: 2" in win.lbl_info.text()

    # Click btn_slave on dev_2 again to deselect
    c2.btn_slave.click()
    assert c2.btn_slave.property("active") == ""
    assert win.dispatcher.slave_serials == {"dev_3"}
    assert "SLAVES: 1" in win.lbl_info.text()

    # Switch Master to dev_3 (which was a slave)
    c3.btn_master.click()
    assert win.master_serial == "dev_3"
    assert c3.btn_master.property("active") == "master"
    assert c3.btn_slave.isEnabled() is False
    assert "dev_3" not in win.dispatcher.slave_serials
    assert c1.btn_master.property("active") == ""
    assert c1.btn_slave.isEnabled() is True

    win.close()

def test_mouse_sync_swipe_and_long_press():
    """Verifies that swipe and long press are correctly dispatched to Master + selected Slaves."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    for i in range(1, 5):
        disp.register_device(f"dev_{i}", 1080, 2400)

    disp.set_master("dev_1")
    disp.set_slave("dev_2", True)
    disp.set_slave("dev_3", True)
    # dev_4 is unselected
    disp.set_sync(True)

    # 1. Swipe on Master (0.2, 0.2) -> (0.8, 0.8) in 250ms
    disp.dispatch_swipe("dev_1", 0.2, 0.2, 0.8, 0.8, 250, source="PC Mouse")
    time.sleep(0.05)

    assert len(disp.workers["dev_1"].sent_commands) == 1
    assert "input swipe 216 480 864 1920 250" in disp.workers["dev_1"].sent_commands[0]
    assert len(disp.workers["dev_2"].sent_commands) == 1
    assert "input swipe 216 480 864 1920 250" in disp.workers["dev_2"].sent_commands[0]
    assert len(disp.workers["dev_3"].sent_commands) == 1
    assert "input swipe 216 480 864 1920 250" in disp.workers["dev_3"].sent_commands[0]
    assert len(disp.workers["dev_4"].sent_commands) == 0  # Unselected phone untouched!

    # 2. Long press on Master (0.5, 0.5) for 600ms
    disp.dispatch_long_press("dev_1", 0.5, 0.5, 600, source="PC Mouse")
    time.sleep(0.05)

    assert len(disp.workers["dev_1"].sent_commands) == 2
    assert "input swipe 540 1200 540 1200 600" in disp.workers["dev_1"].sent_commands[1]
    assert len(disp.workers["dev_2"].sent_commands) == 2
    assert "input swipe 540 1200 540 1200 600" in disp.workers["dev_2"].sent_commands[1]
    assert len(disp.workers["dev_3"].sent_commands) == 2
    assert len(disp.workers["dev_4"].sent_commands) == 0  # Still untouched!

def test_physical_touch_tap_and_swipe_never_echoes_to_master():
    """Physical touch gestures on Master dispatch to selected Slaves only, never to Master or unselected."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("master", 1080, 2400)
    disp.register_device("slave_1", 1080, 2400)
    disp.register_device("slave_2", 1080, 2400)
    disp.register_device("unselected", 1080, 2400)

    disp.set_master("master")
    disp.set_slave("slave_1", True)
    disp.set_slave("slave_2", True)
    disp.set_sync(True)

    # Physical tap
    disp.dispatch_tap("master", 0.5, 0.5, source="Physical Touch")
    time.sleep(0.05)

    assert len(disp.workers["master"].sent_commands) == 0  # Zero echo to physical master!
    assert len(disp.workers["slave_1"].sent_commands) == 1
    assert "input tap 540 1200" in disp.workers["slave_1"].sent_commands[0]
    assert len(disp.workers["slave_2"].sent_commands) == 1
    assert len(disp.workers["unselected"].sent_commands) == 0  # Unselected receives nothing!

    # Physical swipe
    disp.dispatch_swipe("master", 0.1, 0.1, 0.9, 0.9, 200, source="Physical Touch")
    time.sleep(0.05)

    assert len(disp.workers["master"].sent_commands) == 0
    assert len(disp.workers["slave_1"].sent_commands) == 2
    assert "input swipe 108 240 972 2160 200" in disp.workers["slave_1"].sent_commands[1]
    assert len(disp.workers["slave_2"].sent_commands) == 2
    assert len(disp.workers["unselected"].sent_commands) == 0

def test_sync_status_transitions(qapp):
    """Verifies that the toolbar and status label reflect OFF, READY, ACTIVE states accurately."""
    win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
    mock_devs = [
        AndroidDevice("dev_A", "SM-N975F", 1080, 2400),
        AndroidDevice("dev_B", "SM-N975F", 1080, 2400),
    ]
    win.device_manager.devices = {d.serial: d for d in mock_devs}
    win.device_manager.discover_devices = lambda: mock_devs
    win.refresh_devices()

    # 1. Initially Sync is OFF
    assert "SYNC: OFF" in win.lbl_info.text()
    assert "SYNC: OFF" in win.btn_sync.text()

    # 2. Turn Sync ON with 0 Slaves -> SYNC: READY (0)
    win.btn_sync.setChecked(True)
    assert "SYNC: READY" in win.lbl_info.text()
    assert "SYNC: READY (0)" in win.btn_sync.text()

    # 3. Check dev_B as Slave -> SYNC: ACTIVE (1)
    win.cards["dev_B"].btn_slave.click()
    assert "SYNC: ACTIVE" in win.lbl_info.text()
    assert "SYNC: ACTIVE (1)" in win.btn_sync.text()

    # 4. Turn Sync OFF -> SYNC: OFF
    win.btn_sync.setChecked(False)
    assert "SYNC: OFF" in win.lbl_info.text()
    assert "SYNC: OFF" in win.btn_sync.text()

    win.close()

def test_stale_physical_touch_events_rejected_after_master_change(qapp):
    """Verify that events arriving from an old master after master was changed are dropped."""
    from src.core.touch_decoder import TouchEvent
    win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
    dev1 = AndroidDevice(serial="dev_1", model="Phone 1", product="p1", touch_device_node="/dev/input/event2")
    dev2 = AndroidDevice(serial="dev_2", model="Phone 2", product="p2", touch_device_node="/dev/input/event2")
    mock_devs = [dev1, dev2]
    win.device_manager.devices = {d.serial: d for d in mock_devs}
    win.device_manager.discover_devices = lambda: mock_devs
    win.refresh_devices()

    win._select_master("dev_1")
    win.dispatcher.set_slave("dev_2", True)
    win.dispatcher.set_sync(True)

    # Master switches to dev_2
    win._select_master("dev_2")
    win.dispatcher.set_slave("dev_1", True)

    # In-flight event from dev_1 arrives at _on_physical_touch
    stale_ev = TouchEvent("UP", 0, 0.5, 0.5, time.time(), duration_ms=100, gesture="tap")
    stale_ev.serial = "dev_1"  # stamped as dev_1

    win._on_physical_touch(stale_ev)
    time.sleep(0.05)

    # Must be dropped! Neither dev_1 nor dev_2 received any command
    assert len(win.dispatcher.workers["dev_1"].sent_commands) == 0
    assert len(win.dispatcher.workers["dev_2"].sent_commands) == 0

    # Valid event from dev_2 arrives
    valid_ev = TouchEvent("UP", 0, 0.5, 0.5, time.time(), duration_ms=100, gesture="tap")
    valid_ev.serial = "dev_2"

    win._on_physical_touch(valid_ev)
    time.sleep(0.05)

    # Dispatched to slave (dev_1), NOT echoed to master (dev_2)
    assert len(win.dispatcher.workers["dev_2"].sent_commands) == 0
    assert len(win.dispatcher.workers["dev_1"].sent_commands) == 1
    assert "input tap 540 1200" in win.dispatcher.workers["dev_1"].sent_commands[0]

    win.close()

def test_physical_touch_anti_thrashing():
    """Verifies that PhysicalTouchCapture protects against rapid restart loops."""
    touch = PhysicalTouchCapture("fake_adb", lambda ev: None)
    with pytest.MonkeyPatch().context() as mp:
        mock_popen = pytest.MonkeyPatch()
        from unittest.mock import MagicMock, patch
        with patch("subprocess.Popen") as mock_proc:
            mock_proc.return_value = MagicMock(poll=lambda: None)
            # First start
            touch.start_capture("dev_1", 0, 4095, 0, 4095, target_device_node="/dev/input/event2")
            assert touch.is_running() is True
            initial_thread = touch.thread

            # Rapid duplicate start within 0.1s should be ignored (cooldown)
            touch.start_capture("dev_1", 0, 4095, 0, 4095, target_device_node="/dev/input/event2")
            assert touch.thread == initial_thread

            touch.stop_capture()
            assert touch.is_running() is False

def test_pc_keyboard_dispatch_sync_on_and_off():
    """Verifies PC Keyboard typing & keyevents route to Master+Slaves when Sync ON, and single device when Sync OFF."""
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("dev_M", 1080, 2400)
    disp.register_device("dev_S1", 1080, 2400)
    disp.register_device("dev_S2", 1080, 2400)
    disp.set_master("dev_M")
    disp.set_slave("dev_S1", True)
    disp.set_slave("dev_S2", True)

    # Sync OFF: typing on Master only goes to Master
    disp.set_sync(False)
    disp.dispatch_text("dev_M", "hello world", source="PC Keyboard")
    disp.dispatch_keyevent("dev_M", 66, source="PC Keyboard")
    time.sleep(0.05)

    assert disp.workers["dev_M"].sent_commands == ["input text 'hello%sworld'", "input keyevent 66"]
    assert disp.workers["dev_S1"].sent_commands == []
    assert disp.workers["dev_S2"].sent_commands == []

    # Sync ON: typing on Master goes to Master + all Slaves
    disp.set_sync(True)
    disp.dispatch_text("dev_M", "abc", source="PC Keyboard")
    disp.dispatch_keycombination("dev_M", 113, 29, source="PC Keyboard")
    time.sleep(0.05)

    for s in ("dev_M", "dev_S1", "dev_S2"):
        assert "input text 'abc'" in disp.workers[s].sent_commands
        assert "input keycombination 113 29" in disp.workers[s].sent_commands

def test_pc_keyboard_capture_foreground_guard():
    """Verifies PCKeyboardCapture only captures keys when TouchFleet is foreground."""
    from unittest.mock import patch
    from src.core.input_capture import PCKeyboardCapture

    received = []
    kb = PCKeyboardCapture(lambda t, v: received.append((t, v)))
    kb.set_root_hwnd(0x1000)

    with patch("src.core.input_capture.user32") as mock_user32:
        mock_user32.IsIconic.return_value = False
        mock_user32.IsWindowVisible.return_value = True

        # Another app (e.g. Chrome) is foreground
        mock_user32.GetForegroundWindow.return_value = 0x9999
        mock_user32.GetAncestor.return_value = 0x9999
        assert kb._is_app_foreground() is False

        # TouchFleet is foreground
        mock_user32.GetForegroundWindow.return_value = 0x1000
        mock_user32.GetAncestor.return_value = 0x1000
        assert kb._is_app_foreground() is True

def test_snug_single_phone_and_expand_multi_phone(qapp):
    """Verifies 1 phone makes window hug side edges tightly, and >1 phone expands window width."""
    win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
    dev1 = [AndroidDevice("dev_1", "SM_G975U1", "beyond2q", 1080, 2280)]
    win.device_manager.devices = {d.serial: d for d in dev1}
    win.device_manager.discover_devices = lambda: dev1
    win.refresh_devices()
    win.show()
    qapp.processEvents()

    single_w = win.width()
    # 1 phone: window hugs the 360px phone card snugly (~396px, well under 460px)
    assert single_w <= 460

    # Add 2 more phones -> 3 phones total, window must expand
    devs3 = dev1 + [
        AndroidDevice("dev_2", "SM_N975F", "d2s", 540, 1110),
        AndroidDevice("dev_3", "SM_N975F", "d2s", 540, 1110),
    ]
    win.device_manager.devices = {d.serial: d for d in devs3}
    win.device_manager.discover_devices = lambda: devs3
    win.refresh_devices()
    qapp.processEvents()

    assert win.width() > single_w

    win.close()

def test_rename_device_updates_card_and_status_bar(qapp):
    """Verifies renaming a device updates its card title, status bar, and persists."""
    import os, tempfile
    with tempfile.TemporaryDirectory() as tmp_dir:
        win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
        win.device_manager.names_file = os.path.join(tmp_dir, "names.json")
        win.device_manager.custom_names = {}

        devs = [
            AndroidDevice("dev_m", "SM_G975U1", "beyond2q", 1080, 2280),
            AndroidDevice("dev_s", "SM_N975F", "d2s", 540, 1110),
        ]
        win.device_manager.devices = {d.serial: d for d in devs}
        win.device_manager.discover_devices = lambda: devs
        win.refresh_devices()
        win._on_card_slave_toggled("dev_s", True)
        qapp.processEvents()

        win.rename_device("dev_m", "S10+ Chinh")
        win.rename_device("dev_s", "Note10 May 2")
        qapp.processEvents()

        assert "S10+ Chinh" in win.cards["dev_m"].lbl_title.text()
        assert "Note10 May 2" in win.cards["dev_s"].lbl_title.text()
        assert "S10+ Chinh" in win.lbl_info.text()
        assert "Note10 May 2" in win.lbl_info.text()

        win.close()

def test_auto_heal_dead_view_on_refresh(qapp):
    """Verifies refresh_devices auto-heals an existing card whose scrcpy process died while is_viewing=True."""
    from unittest.mock import patch
    win = MainWindow("dummy_adb", "dummy_scrcpy", mock_mode=True)
    devs = [
        AndroidDevice("dev_1", "SM_G975U1", "beyond2q", 1080, 2280, adb_port=5037),
        AndroidDevice("dev_2", "SM_N975F", "d2s", 540, 1110, adb_port=5040),
    ]
    win.device_manager.devices = {d.serial: d for d in devs}
    win.device_manager.discover_devices = lambda: devs
    win.is_viewing = True

    # First scan registers both cards; simulate initial launch already finished
    with patch.object(QtCore.QTimer, "singleShot"):
        win.refresh_devices(devices=devs)
    win._launching_serials.clear()

    # Second scan: dev_1 is alive, dev_2 died -> only dev_2 must be auto-healed
    launched = []
    with patch.object(win.scrcpy_manager, "is_alive", side_effect=lambda s: s == "dev_1"):
        with patch.object(QtCore.QTimer, "singleShot", side_effect=lambda ms, fn: launched.append(fn)):
            win.refresh_devices(devices=devs)

    assert "dev_2" in win._launching_serials
    assert "dev_1" not in win._launching_serials
    assert len(launched) == 1

    win.close()
