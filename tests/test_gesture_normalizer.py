# tests/test_gesture_normalizer.py
import pytest
from src.core.gesture_normalizer import GestureNormalizer

def test_letterbox_pillarbox():
    # Phone 9:18 (aspect 0.5) inside wider container (aspect 1.0) -> pillarbox
    off_x, off_y, cnt_w, cnt_h = GestureNormalizer.calculate_letterbox(400, 400, 1080, 2160)
    assert cnt_h == 400
    assert cnt_w == 200
    assert off_x == 100
    assert off_y == 0

def test_letterbox_bars():
    # Phone 9:18 inside taller container -> letterbox
    off_x, off_y, cnt_w, cnt_h = GestureNormalizer.calculate_letterbox(200, 600, 1080, 2160)
    assert cnt_w == 200
    assert cnt_h == 400
    assert off_x == 0
    assert off_y == 100

def test_window_to_normalized_center():
    # Click exact center
    norm = GestureNormalizer.window_to_normalized(200, 200, 400, 400, 1080, 2160)
    assert norm is not None
    assert pytest.approx(norm[0], 0.01) == 0.5
    assert pytest.approx(norm[1], 0.01) == 0.5

def test_window_to_normalized_border_ignored():
    # Click in black bar on left (x=20 when content starts at 100)
    norm = GestureNormalizer.window_to_normalized(20, 200, 400, 400, 1080, 2160)
    assert norm is None

def test_normalized_to_device_resolution():
    # 0.5, 0.5 mapped to 1080x2400
    dx, dy = GestureNormalizer.normalized_to_device(0.5, 0.5, 1080, 2400, orientation=0)
    assert dx == 540
    assert dy == 1200

    # 0.5, 0.5 mapped to 540x1110
    dx2, dy2 = GestureNormalizer.normalized_to_device(0.5, 0.5, 540, 1110, orientation=0)
    assert dx2 == 270
    assert dy2 == 555

def test_normalized_to_device_rotation():
    # Top-Left (0.0, 0.0) rotated 90 deg clockwise should become Top-Right (1.0, 0.0)
    dx, dy = GestureNormalizer.normalized_to_device(0.0, 0.0, 1000, 2000, orientation=90)
    assert dx == 0
    assert dy == 1999

def test_classify_gesture():
    # Tap: short duration, no movement
    assert GestureNormalizer.classify_gesture(0.5, 0.5, 0.505, 0.505, 100) == "tap"

    # Long press: long duration, no movement
    assert GestureNormalizer.classify_gesture(0.5, 0.5, 0.505, 0.505, 600) == "longpress"

    # Swipe: large movement
    assert GestureNormalizer.classify_gesture(0.2, 0.2, 0.6, 0.7, 300) == "swipe"
