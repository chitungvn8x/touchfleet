# tests/test_touch_decoder.py
import pytest
from src.core.touch_decoder import TouchDecoder

def test_touch_decoder_tap():
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=2000)

    # Touch DOWN
    lines = [
        "/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID 00000001",
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_X 000001f4",  # 500
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_Y 000003e8",  # 1000
        "/dev/input/event2: EV_SYN SYN_REPORT 00000000"
    ]
    events = []
    for l in lines:
        events.extend(decoder.process_line(l))

    assert len(events) == 1
    assert events[0].action == "DOWN"
    assert pytest.approx(events[0].norm_x, 0.01) == 0.5
    assert pytest.approx(events[0].norm_y, 0.01) == 0.5

    # Touch UP
    lines_up = [
        "/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID ffffffff",
        "/dev/input/event2: EV_SYN SYN_REPORT 00000000"
    ]
    events_up = []
    for l in lines_up:
        events_up.extend(decoder.process_line(l))

    assert len(events_up) == 1
    assert events_up[0].action == "UP"
    assert pytest.approx(events_up[0].norm_x, 0.01) == 0.5
    assert pytest.approx(events_up[0].norm_y, 0.01) == 0.5

def test_touch_decoder_multi_slot():
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=1000)

    # Slot 0 DOWN
    s0_lines = [
        "/dev/input/event2: EV_ABS ABS_MT_SLOT 00000000",
        "/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID 00000001",
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_X 000000c8",  # 200 -> 0.2
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_Y 000000c8",  # 200 -> 0.2
        "/dev/input/event2: EV_SYN SYN_REPORT 00000000"
    ]
    ev0 = []
    for l in s0_lines:
        ev0.extend(decoder.process_line(l))
    assert len(ev0) == 1
    assert ev0[0].slot == 0
    assert ev0[0].action == "DOWN"

    # Slot 1 DOWN
    s1_lines = [
        "/dev/input/event2: EV_ABS ABS_MT_SLOT 00000001",
        "/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID 00000002",
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_X 00000320",  # 800 -> 0.8
        "/dev/input/event2: EV_ABS ABS_MT_POSITION_Y 00000320",  # 800 -> 0.8
        "/dev/input/event2: EV_SYN SYN_REPORT 00000000"
    ]
    ev1 = []
    for l in s1_lines:
        ev1.extend(decoder.process_line(l))
    assert len(ev1) == 1
    assert ev1[0].slot == 1
    assert ev1[0].action == "DOWN"
    assert pytest.approx(ev1[0].norm_x, 0.01) == 0.8

def test_touch_decoder_ignore_unrelated_device():
    # Only listen to event2
    decoder = TouchDecoder(target_device_node="event2")
    events = decoder.process_line("/dev/input/event5: EV_ABS ABS_MT_TRACKING_ID 00000001")
    assert len(events) == 0

def test_touch_decoder_swipe():
    """Verify swipe classification when finger moves > 0.03 normalized distance."""
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=1000, target_device_node="/dev/input/event2")

    # DOWN at (200, 200) -> (0.2, 0.2)
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID 00000001")
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_POSITION_X 000000c8")
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_POSITION_Y 000000c8")
    decoder.process_line("/dev/input/event2: EV_SYN SYN_REPORT 00000000")

    # MOVE to (600, 600) -> (0.6, 0.6)
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_POSITION_X 00000258")
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_POSITION_Y 00000258")
    decoder.process_line("/dev/input/event2: EV_SYN SYN_REPORT 00000000")

    # UP
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID ffffffff")
    events = decoder.process_line("/dev/input/event2: EV_SYN SYN_REPORT 00000000")

    assert len(events) == 1
    ev = events[0]
    assert ev.action == "UP"
    assert ev.gesture == "swipe"
    assert pytest.approx(ev.start_norm_x, 0.01) == 0.2
    assert pytest.approx(ev.start_norm_y, 0.01) == 0.2
    assert pytest.approx(ev.end_norm_x, 0.01) == 0.6
    assert pytest.approx(ev.end_norm_y, 0.01) == 0.6

def test_touch_decoder_longpress():
    """Verify longpress classification when finger stays stationary for >= 500ms."""
    import time
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=1000, target_device_node="/dev/input/event2")

    # DOWN at (500, 500)
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID 00000001")
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_POSITION_X 000001f4")
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_POSITION_Y 000001f4")
    decoder.process_line("/dev/input/event2: EV_SYN SYN_REPORT 00000000")

    # Simulate 550ms hold time
    decoder.slots[0].start_time = time.time() - 0.55

    # UP
    decoder.process_line("/dev/input/event2: EV_ABS ABS_MT_TRACKING_ID ffffffff")
    events = decoder.process_line("/dev/input/event2: EV_SYN SYN_REPORT 00000000")

    assert len(events) == 1
    ev = events[0]
    assert ev.action == "UP"
    assert ev.gesture == "longpress"
    assert ev.duration_ms >= 500.0

def test_touch_decoder_single_device_node_format():
    """Verify decoding when getevent targets a single device node (no /dev/input/eventX prefix)."""
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=2000, target_device_node="/dev/input/event2")

    # Lines from `getevent -lt /dev/input/event2` (no device name prefix)
    lines = [
        "[   12345.678901] EV_ABS       ABS_MT_TRACKING_ID   00000001",
        "[   12345.678902] EV_ABS       ABS_MT_POSITION_X    000001f4",  # 500
        "[   12345.678903] EV_ABS       ABS_MT_POSITION_Y    000003e8",  # 1000
        "[   12345.678904] EV_SYN       SYN_REPORT           00000000",
        "[   12345.778905] EV_ABS       ABS_MT_TRACKING_ID   ffffffff",
        "[   12345.778906] EV_SYN       SYN_REPORT           00000000",
    ]
    events = []
    for l in lines:
        events.extend(decoder.process_line(l))

    assert len(events) == 2
    assert events[0].action == "DOWN"
    assert pytest.approx(events[0].norm_x, 0.01) == 0.5
    assert pytest.approx(events[0].norm_y, 0.01) == 0.5
    assert events[1].action == "UP"
    assert events[1].gesture == "tap"
    assert pytest.approx(events[1].norm_x, 0.01) == 0.5
    assert pytest.approx(events[1].norm_y, 0.01) == 0.5

def test_touch_decoder_no_timestamp_no_prefix():
    """Verify decoding when getevent has neither timestamp nor prefix."""
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=2000, target_device_node="/dev/input/event2")
    lines = [
        "EV_ABS       ABS_MT_TRACKING_ID   00000001",
        "EV_ABS       ABS_MT_POSITION_X    000001f4",
        "EV_ABS       ABS_MT_POSITION_Y    000003e8",
        "EV_SYN       SYN_REPORT           00000000",
    ]
    events = []
    for l in lines:
        events.extend(decoder.process_line(l))
    assert len(events) == 1
    assert events[0].action == "DOWN"

def test_touch_decoder_repeated_tap_same_coords():
    """Verify that repeated taps at the same position retain coordinates when driver omits POSITION_X/Y."""
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=1000, target_device_node="/dev/input/event2")

    # Tap 1 at (500, 500)
    lines_tap1 = [
        "[   1.000] EV_ABS ABS_MT_TRACKING_ID 00000001",
        "[   1.001] EV_ABS ABS_MT_POSITION_X 000001f4",
        "[   1.002] EV_ABS ABS_MT_POSITION_Y 000001f4",
        "[   1.003] EV_SYN SYN_REPORT 00000000",
        "[   1.100] EV_ABS ABS_MT_TRACKING_ID ffffffff",
        "[   1.101] EV_SYN SYN_REPORT 00000000",
    ]
    evs1 = []
    for l in lines_tap1:
        evs1.extend(decoder.process_line(l))
    assert len(evs1) == 2
    assert evs1[1].action == "UP"
    assert evs1[1].gesture == "tap"
    assert pytest.approx(evs1[1].end_norm_x, 0.01) == 0.5
    assert pytest.approx(evs1[1].end_norm_y, 0.01) == 0.5

    # Tap 2 at SAME spot: Driver sends tracking ID but omits POSITION_X and POSITION_Y
    lines_tap2 = [
        "[   1.200] EV_ABS ABS_MT_TRACKING_ID 00000002",
        "[   1.201] EV_SYN SYN_REPORT 00000000",
        "[   1.300] EV_ABS ABS_MT_TRACKING_ID ffffffff",
        "[   1.301] EV_SYN SYN_REPORT 00000000",
    ]
    evs2 = []
    for l in lines_tap2:
        evs2.extend(decoder.process_line(l))
    assert len(evs2) == 2
    assert evs2[0].action == "DOWN"
    assert pytest.approx(evs2[0].norm_x, 0.01) == 0.5
    assert pytest.approx(evs2[0].norm_y, 0.01) == 0.5
    assert evs2[1].action == "UP"
    assert evs2[1].gesture == "tap"
    assert pytest.approx(evs2[1].end_norm_x, 0.01) == 0.5
    assert pytest.approx(evs2[1].end_norm_y, 0.01) == 0.5

def test_touch_decoder_tracking_id_change_without_up():
    """Verify that if tracking ID changes on a slot while is_down is True, the old touch is closed and new touch starts."""
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=1000, target_device_node="/dev/input/event2")

    # Touch 1 DOWN
    decoder.process_line("[ 1.000] EV_ABS ABS_MT_TRACKING_ID 00000001")
    decoder.process_line("[ 1.001] EV_ABS ABS_MT_POSITION_X 000001f4")
    decoder.process_line("[ 1.002] EV_ABS ABS_MT_POSITION_Y 000001f4")
    evs1 = decoder.process_line("[ 1.003] EV_SYN SYN_REPORT 00000000")
    assert len(evs1) == 1
    assert evs1[0].action == "DOWN"

    # Driver sends new tracking_id directly without sending ffffffff first
    decoder.process_line("[ 1.100] EV_ABS ABS_MT_TRACKING_ID 00000002")
    decoder.process_line("[ 1.101] EV_ABS ABS_MT_POSITION_X 00000258") # 600
    decoder.process_line("[ 1.102] EV_ABS ABS_MT_POSITION_Y 00000258") # 600
    evs2 = decoder.process_line("[ 1.103] EV_SYN SYN_REPORT 00000000")

    # Should have synthesized UP for old touch, and DOWN for new touch!
    assert len(evs2) == 2
    assert evs2[0].action == "UP"
    assert evs2[1].action == "DOWN"
    assert pytest.approx(evs2[1].norm_x, 0.01) == 0.6

def test_touch_decoder_syn_dropped():
    """Verify that SYN_DROPPED resets stuck slots cleanly."""
    decoder = TouchDecoder(min_x=0, max_x=1000, min_y=0, max_y=1000, target_device_node="/dev/input/event2")
    decoder.process_line("[ 1.000] EV_ABS ABS_MT_TRACKING_ID 00000001")
    decoder.process_line("[ 1.001] EV_ABS ABS_MT_POSITION_X 000001f4")
    decoder.process_line("[ 1.002] EV_ABS ABS_MT_POSITION_Y 000001f4")
    decoder.process_line("[ 1.003] EV_SYN SYN_REPORT 00000000")
    assert decoder.slots[0].is_down is True

    # Kernel drops events
    decoder.process_line("[ 1.050] EV_SYN SYN_DROPPED 00000000")
    assert decoder.slots[0].is_down is False
    assert decoder.slots[0].tracking_id == -1


