# tests/test_aspect_ratio_compensation.py
import pytest
from src.core.gesture_normalizer import GestureNormalizer
from src.core.input_dispatcher import InputDispatcher

def test_s10_to_note10_cutout_and_aspect_compensation():
    """
    S10+ is 1080x2280 with a 107px camera cutout inset at the top (content: y=107..2280, height=2173).
    Note 10+ is 540x1110 with 0px cutout at top (content: y=0..1110, height=1110).
    """
    # 1. Top of game content on S10+ (y = 107) -> should map exactly to top of Note 10+ (y = 0)
    norm_y_top = 107 / 2280.0
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.5, norm_y_top,
        src_w=1080, src_h=2280, src_top_inset=107, src_bot_inset=0,
        dst_w=540, dst_h=1110, dst_top_inset=0, dst_bot_inset=0
    )
    assert dx == 270
    assert dy == 0  # Landed exactly at the top of the Note 10+ screen!

    # 2. Bottom of game content on S10+ (y = 2280) -> should map exactly to bottom of Note 10+ (y = 1109)
    norm_y_bot = 1.0
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.5, norm_y_bot,
        src_w=1080, src_h=2280, src_top_inset=107, src_bot_inset=0,
        dst_w=540, dst_h=1110, dst_top_inset=0, dst_bot_inset=0
    )
    assert dx == 270
    assert dy == 1109  # Landed exactly at the bottom of the Note 10+ screen!

    # 3. Center of game content on S10+ (y = 107 + 2173 / 2 = 1193.5) -> should map exactly to center of Note 10+ (y = 555)
    norm_y_mid = 1193.5 / 2280.0
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.5, norm_y_mid,
        src_w=1080, src_h=2280, src_top_inset=107, src_bot_inset=0,
        dst_w=540, dst_h=1110, dst_top_inset=0, dst_bot_inset=0
    )
    assert dx == 270
    assert abs(dy - 555) <= 1  # Landed within 1px of center!

    # 4. Cutout bar click (user clicked above y=107 on S10+ camera bar) -> should clamp to y=0 on Note 10+
    norm_y_cutout = 50 / 2280.0
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.5, norm_y_cutout,
        src_w=1080, src_h=2280, src_top_inset=107, src_bot_inset=0,
        dst_w=540, dst_h=1110, dst_top_inset=0, dst_bot_inset=0
    )
    assert dx == 270
    assert dy == 0

def test_note10_to_s10_inverse_compensation():
    """
    Inverse: When Note 10+ (top=0) is Master and S10+ (top=107) is Slave.
    """
    # 1. Top of Note 10+ (y = 0) -> should map to S10+ game top (y = 107)
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.5, 0.0,
        src_w=540, src_h=1110, src_top_inset=0, src_bot_inset=0,
        dst_w=1080, dst_h=2280, dst_top_inset=107, dst_bot_inset=0
    )
    assert dx == 540
    assert dy == 107

    # 2. Bottom of Note 10+ (y = 1110) -> should map to S10+ game bottom (y = 2279)
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.5, 1.0,
        src_w=540, src_h=1110, src_top_inset=0, src_bot_inset=0,
        dst_w=1080, dst_h=2280, dst_top_inset=107, dst_bot_inset=0
    )
    assert dx == 540
    assert dy == 2279

    # 3. Center of Note 10+ (y = 555, norm_y = 0.5) -> should map to S10+ game center (y = 1194)
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.5, 0.5,
        src_w=540, src_h=1110, src_top_inset=0, src_bot_inset=0,
        dst_w=1080, dst_h=2280, dst_top_inset=107, dst_bot_inset=0
    )
    assert dx == 540
    assert abs(dy - 1194) <= 1

def test_note10_to_note10_identical_mapping():
    """Mapping between two Note 10+ devices (both 540x1110, top=0) should be exact 1:1."""
    dx, dy = GestureNormalizer.map_normalized_to_target(
        0.4, 0.6,
        src_w=540, src_h=1110, src_top_inset=0, src_bot_inset=0,
        dst_w=540, dst_h=1110, dst_top_inset=0, dst_bot_inset=0
    )
    assert dx == int(round(0.4 * 540))
    assert dy == int(round(0.6 * 1110))

def test_input_dispatcher_with_compensated_devices():
    """
    Test InputDispatcher routing when S10+ is Master and Note 10+ is Slave.
    """
    disp = InputDispatcher(adb_path="mock_adb", mock_mode=True)
    # Register S10+ with cutout 107px
    disp.register_device("s10_master", 1080, 2280, top_inset=107, bottom_inset=0)
    # Register Note 10+ with cutout 0px
    disp.register_device("n10_slave", 540, 1110, top_inset=0, bottom_inset=0)

    disp.set_master("s10_master")
    disp.set_slave("n10_slave", True)
    disp.set_sync(True)

    # 1. PC Mouse click on S10+ top game bar (y = 107 -> norm_y = 107/2280)
    norm_y = 107.0 / 2280.0
    disp.dispatch_tap("s10_master", 0.5, norm_y, source="PC Mouse")
    import time
    time.sleep(0.05)

    s10_worker = disp.workers["s10_master"]
    n10_worker = disp.workers["n10_slave"]

    # S10+ receives exact coordinate y=107
    assert s10_worker.sent_commands[-1] == "input tap 540 107"
    # Note 10+ receives compensated coordinate y=0
    assert n10_worker.sent_commands[-1] == "input tap 270 0"

    # 2. Physical touch swipe from S10+ mid to bottom
    disp.dispatch_swipe("s10_master", 0.5, norm_y, 0.5, 1.0, 200, source="Physical Touch")
    time.sleep(0.05)
    # S10+ as master does NOT receive physical touch echoed back
    assert len(s10_worker.sent_commands) == 1
    # Note 10+ receives swipe from (270, 0) to (270, 1109)
    assert n10_worker.sent_commands[-1] == "input swipe 270 0 270 1109 200"

    disp.stop_all()
