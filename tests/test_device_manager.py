# tests/test_device_manager.py
import pytest
from unittest.mock import MagicMock, patch
from src.core.device_manager import DeviceManager, AndroidDevice

def test_device_discovery_parsing():
    sample_output = """List of devices attached
aaaa1111bbbb2222       device product:d2sxx model:SM_N975F device:d2s transport_id:1
eeee5555ffff6666       device product:d2sxx model:SM_N975F device:d2s transport_id:3
R5TEST00001            device product:beyond2qlteue model:SM_G975U1 device:beyond2q transport_id:8
offline_dev            offline
"""
    dm = DeviceManager("fake_adb")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(stdout=sample_output, returncode=0)
        # Prevent secondary queries in unit test
        with patch.object(dm, "_query_device_properties"):
            devs = dm.discover_devices()

    assert len(devs) == 3
    serials = [d.serial for d in devs]
    assert "aaaa1111bbbb2222" in serials
    assert "R5TEST00001" in serials
    assert "offline_dev" not in serials  # Only online 'device' status

    note10 = dm.devices["aaaa1111bbbb2222"]
    assert note10.model == "SM_N975F"
    assert note10.product == "d2sxx"

def test_query_override_resolution():
    dm = DeviceManager("fake_adb")
    dev = AndroidDevice(serial="test1", model="test", product="test")

    wm_size_output = "Physical size: 1440x2960\nOverride size: 540x1110\n"
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(stdout=wm_size_output, returncode=0)
        dm._query_device_properties(dev)

    # Should take override size (active resolution)
    assert dev.width == 540
    assert dev.height == 1110

def test_touchscreen_node_prioritization():
    """Verify that sec_touchscreen (INPUT_PROP_DIRECT) is preferred over sec_touchpad (INPUT_PROP_POINTER)."""
    dm = DeviceManager("fake_adb")
    dev = AndroidDevice(serial="R5TEST00001", model="SM_G975U1", product="beyond2qlteue")

    getevent_p_output = """add device 1: /dev/input/event12
  name:     "sm8150-tavil-snd-card Button Jack"
add device 8: /dev/input/event2
  name:     "sec_touchscreen"
  events:
    ABS (0003): 0035  : value 0, min 0, max 4095, fuzz 0, flat 0, resolution 0
                0036  : value 0, min 0, max 4095, fuzz 0, flat 0, resolution 0
  input props:
    INPUT_PROP_DIRECT
add device 9: /dev/input/event3
  name:     "sec_touchpad"
  events:
    ABS (0003): 0035  : value 0, min 0, max 4095, fuzz 0, flat 0, resolution 0
                0036  : value 0, min 0, max 4095, fuzz 0, flat 0, resolution 0
  input props:
    INPUT_PROP_POINTER
"""
    def mock_subprocess_run(cmd, *args, **kwargs):
        if "wm" in cmd:
            return MagicMock(stdout="Physical size: 1080x2280\n", returncode=0)
        elif "getevent" in cmd:
            return MagicMock(stdout=getevent_p_output, returncode=0)
        return MagicMock(stdout="", returncode=0)

    with patch("subprocess.run", side_effect=mock_subprocess_run):
        dm._query_device_properties(dev)

    # Must select event2 (sec_touchscreen), NOT event3 (sec_touchpad)!
    assert dev.touch_device_node == "/dev/input/event2"
    assert dev.touch_min_x == 0
    assert dev.touch_max_x == 4095
    assert dev.touch_min_y == 0
    assert dev.touch_max_y == 4095

def test_device_without_touchscreen_node():
    """Verify that devices with no MT_X/MT_Y digitizer result in touch_device_node = None."""
    dm = DeviceManager("fake_adb")
    dev = AndroidDevice(serial="aaaa1111bbbb2222", model="SM_N975F", product="d2sxx")

    getevent_p_output = """add device 1: /dev/input/event6
  name:     "grip_sensor"
add device 2: /dev/input/event3
  name:     "sec_e-pen"
  events:
    ABS (0003): 0018  : value 0, min 0, max 4095
"""
    def mock_subprocess_run(cmd, *args, **kwargs):
        if "wm" in cmd:
            return MagicMock(stdout="Physical size: 1440x2960\n", returncode=0)
        elif "getevent" in cmd:
            return MagicMock(stdout=getevent_p_output, returncode=0)
        return MagicMock(stdout="", returncode=0)

    with patch("subprocess.run", side_effect=mock_subprocess_run):
        dm._query_device_properties(dev)

    assert dev.touch_device_node is None

def test_multi_port_device_discovery():
    """Verify that devices across multiple active ADB ports (5037 and 5038) are discovered and tagged."""
    port_5037_out = """List of devices attached
aaaa1111bbbb2222       device product:d2sxx model:SM_N975F device:d2s transport_id:1
R5TEST00001            device product:beyond2qlteue model:SM_G975U1 device:beyond2q transport_id:8
"""
    port_5038_out = """List of devices attached
cccc3333dddd4444       device product:d2sxx model:SM_N975F device:d2s transport_id:3
"""
    dm = DeviceManager("fake_adb", adb_ports=[5037, 5038])

    def mock_run(cmd, *args, **kwargs):
        if "-P" in cmd:
            idx = cmd.index("-P")
            port = int(cmd[idx + 1])
            if port == 5037:
                return MagicMock(stdout=port_5037_out, returncode=0)
            elif port == 5038:
                return MagicMock(stdout=port_5038_out, returncode=0)
        return MagicMock(stdout="", returncode=0)

    with patch("subprocess.run", side_effect=mock_run):
        with patch.object(dm, "_query_device_properties"):
            devs = dm.discover_devices()

    assert len(devs) == 3
    serials = [d.serial for d in devs]
    assert "aaaa1111bbbb2222" in serials
    assert "R5TEST00001" in serials
    assert "cccc3333dddd4444" in serials

    assert dm.devices["aaaa1111bbbb2222"].adb_port == 5037
    assert dm.devices["R5TEST00001"].adb_port == 5037
    assert dm.devices["cccc3333dddd4444"].adb_port == 5038

def test_persistent_custom_device_names():
    """Verify custom device names persist to JSON and survive DeviceManager restarts."""
    import os, tempfile
    with tempfile.TemporaryDirectory() as tmp_dir:
        names_file = os.path.join(tmp_dir, "device_names.json")
        sample_output = """List of devices attached
aaaa1111bbbb2222       device product:d2sxx model:SM_N975F device:d2s transport_id:1
R5TEST00001            device product:beyond2qlteue model:SM_G975U1 device:beyond2q transport_id:8
"""
        dm1 = DeviceManager("fake_adb", adb_ports=[5037], names_file=names_file)
        with patch("subprocess.run", return_value=MagicMock(stdout=sample_output, returncode=0)):
            with patch.object(dm1, "_query_device_properties"):
                dm1.discover_devices()

        dm1.set_custom_name("aaaa1111bbbb2222", "Phone 1")
        assert dm1.devices["aaaa1111bbbb2222"].display_name == "Phone 1"
        assert dm1.devices["R5TEST00001"].display_name == "SM_G975U1"

        # Simulate app restart with a brand new DeviceManager
        dm2 = DeviceManager("fake_adb", adb_ports=[5037], names_file=names_file)
        with patch("subprocess.run", return_value=MagicMock(stdout=sample_output, returncode=0)):
            with patch.object(dm2, "_query_device_properties"):
                dm2.discover_devices()

        assert dm2.devices["aaaa1111bbbb2222"].custom_name == "Phone 1"
        assert dm2.devices["aaaa1111bbbb2222"].display_name == "Phone 1"

        # Clearing custom name reverts to model
        dm2.set_custom_name("aaaa1111bbbb2222", "   ")
        assert dm2.devices["aaaa1111bbbb2222"].display_name == "SM_N975F"

def test_discover_devices_on_port_5040():
    """Verify get_active_adb_ports scans 5038..5045 (e.g., 5040) so phones on higher ports are never missed."""
    dm = DeviceManager("fake_adb")

    def fake_connect(addr, timeout=0.25):
        host, port = addr
        if port == 5040:
            sock = MagicMock()
            sock.__enter__ = lambda s: s
            sock.__exit__ = lambda s, *a: None
            sock.recv.return_value = b"OKAY"
            return sock
        raise ConnectionRefusedError("closed")

    with patch("socket.create_connection", side_effect=fake_connect):
        ports = dm.get_active_adb_ports()

    assert 5037 in ports
    assert 5040 in ports
