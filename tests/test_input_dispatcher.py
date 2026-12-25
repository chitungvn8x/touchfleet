# tests/test_input_dispatcher.py
import time
import pytest
from src.core.input_dispatcher import InputDispatcher

def test_dispatcher_sync_off():
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("master_1", 1080, 2400)
    disp.register_device("slave_1", 1080, 2400)
    disp.register_device("slave_2", 720, 1280)

    disp.set_master("master_1")
    disp.set_slave("slave_1", True)
    disp.set_slave("slave_2", True)
    disp.set_sync(False)  # Sync is OFF

    # PC Mouse click
    disp.dispatch_tap(0.5, 0.5, source="PC Mouse")
    time.sleep(0.05)

    # Master receives command
    assert len(disp.workers["master_1"].sent_commands) == 1
    assert "input tap 540 1200" in disp.workers["master_1"].sent_commands[0]

    # Slaves receive NOTHING when Sync is OFF!
    assert len(disp.workers["slave_1"].sent_commands) == 0
    assert len(disp.workers["slave_2"].sent_commands) == 0

def test_dispatcher_sync_on_multi_slave():
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("master_1", 1080, 2400)
    disp.register_device("slave_1", 1080, 2400)
    disp.register_device("slave_2", 720, 1280)

    disp.set_master("master_1")
    disp.set_slave("slave_1", True)
    disp.set_slave("slave_2", True)
    disp.set_sync(True)  # Sync is ON

    disp.dispatch_tap(0.5, 0.5, source="PC Mouse")
    time.sleep(0.05)

    # All received command appropriately scaled
    assert len(disp.workers["master_1"].sent_commands) == 1
    assert "input tap 540 1200" in disp.workers["master_1"].sent_commands[0]

    assert len(disp.workers["slave_1"].sent_commands) == 1
    assert "input tap 540 1200" in disp.workers["slave_1"].sent_commands[0]

    # slave_2 is 720x1280 -> 360, 640
    assert len(disp.workers["slave_2"].sent_commands) == 1
    assert "input tap 360 640" in disp.workers["slave_2"].sent_commands[0]

def test_physical_touch_never_relays_to_master():
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("master_1", 1080, 2400)
    disp.register_device("slave_1", 1080, 2400)

    disp.set_master("master_1")
    disp.set_slave("slave_1", True)
    disp.set_sync(True)

    # Physical touch from master
    disp.dispatch_tap(0.2, 0.8, source="Physical Touch")
    time.sleep(0.05)

    # Master MUST NOT receive anything (prevent loop/duplicate)
    assert len(disp.workers["master_1"].sent_commands) == 0

    # Slave 1 receives it
    assert len(disp.workers["slave_1"].sent_commands) == 1
    assert "input tap 216 1920" in disp.workers["slave_1"].sent_commands[0]

def test_master_cannot_be_slave():
    disp = InputDispatcher("dummy_adb", mock_mode=True)
    disp.register_device("dev1", 1080, 2400)
    disp.set_slave("dev1", True)
    assert "dev1" in disp.slave_serials

    # Setting as master removes it from slave set
    disp.set_master("dev1")
    assert "dev1" not in disp.slave_serials
