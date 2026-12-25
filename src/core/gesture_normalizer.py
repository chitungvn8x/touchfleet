# src/core/gesture_normalizer.py
import math
from typing import Tuple, Optional

class GestureNormalizer:
    """Handles resolution normalization, letterboxing/pillarboxing offsets, and rotation."""

    @staticmethod
    def calculate_letterbox(container_w: int, container_h: int, dev_w: int, dev_h: int) -> Tuple[int, int, int, int]:
        """Calculates (offset_x, offset_y, content_w, content_h) for aspect-ratio preserved display."""
        if container_w <= 0 or container_h <= 0 or dev_w <= 0 or dev_h <= 0:
            return 0, 0, max(1, container_w), max(1, container_h)

        aspect_dev = dev_w / dev_h
        aspect_container = container_w / container_h

        if aspect_container > aspect_dev:
            # Pillarbox (black bars on left/right)
            content_h = container_h
            content_w = int(content_h * aspect_dev)
            offset_y = 0
            offset_x = (container_w - content_w) // 2
        else:
            # Letterbox (black bars on top/bottom)
            content_w = container_w
            content_h = int(content_w / aspect_dev)
            offset_x = 0
            offset_y = (container_h - content_h) // 2

        return offset_x, offset_y, max(1, content_w), max(1, content_h)

    @classmethod
    def window_to_normalized(
        cls, x: int, y: int, container_w: int, container_h: int, dev_w: int, dev_h: int
    ) -> Optional[Tuple[float, float]]:
        """Maps local window pixel coordinate (x, y) to normalized (0.0 .. 1.0). Returns None if clicked on border."""
        off_x, off_y, cnt_w, cnt_h = cls.calculate_letterbox(container_w, container_h, dev_w, dev_h)

        rel_x = x - off_x
        rel_y = y - off_y

        if rel_x < 0 or rel_x > cnt_w or rel_y < 0 or rel_y > cnt_h:
            return None

        norm_x = max(0.0, min(1.0, rel_x / cnt_w))
        norm_y = max(0.0, min(1.0, rel_y / cnt_h))
        return norm_x, norm_y

    @classmethod
    def normalized_to_device(
        cls, norm_x: float, norm_y: float, dev_w: int, dev_h: int, orientation: int = 0
    ) -> Tuple[int, int]:
        """Maps normalized (0.0 .. 1.0) coordinates to device pixel coordinates, handling device orientation."""
        # Handle orientation if rotated
        if orientation == 90:
            norm_x, norm_y = norm_y, 1.0 - norm_x
        elif orientation == 180:
            norm_x, norm_y = 1.0 - norm_x, 1.0 - norm_y
        elif orientation == 270:
            norm_x, norm_y = 1.0 - norm_y, norm_x

        dev_x = int(round(norm_x * dev_w))
        dev_y = int(round(norm_y * dev_h))
        return max(0, min(dev_w - 1, dev_x)), max(0, min(dev_h - 1, dev_y))

    @classmethod
    def map_normalized_to_target(
        cls,
        norm_x: float,
        norm_y: float,
        src_w: int,
        src_h: int,
        src_top_inset: int = 0,
        src_bot_inset: int = 0,
        dst_w: int = 1080,
        dst_h: int = 2400,
        dst_top_inset: int = 0,
        dst_bot_inset: int = 0,
        dst_orientation: int = 0,
    ) -> Tuple[int, int]:
        """
        Maps normalized coordinates (norm_x, norm_y) from a source device with aspect-ratio / cutout insets
        to integer pixel coordinates (dst_x, dst_y) on a destination device.
        Compensates for display cutout insets (e.g. S10+ cutout top=107 vs Note 10+ top=0)
        so that content-anchored UI matches across different aspect ratios.
        """
        if src_w <= 0 or src_h <= 0 or dst_w <= 0 or dst_h <= 0:
            return 0, 0

        # Convert source norm_y to source pixel y
        src_pixel_y = norm_y * src_h
        src_content_h = src_h - src_top_inset - src_bot_inset

        # Compute relative vertical position in active content frame [0.0 .. 1.0]
        if src_content_h > 0:
            v_content = (src_pixel_y - src_top_inset) / src_content_h
        else:
            v_content = norm_y
        v_content = max(0.0, min(1.0, v_content))

        # Map relative content position to destination pixel y
        dst_content_h = dst_h - dst_top_inset - dst_bot_inset
        if dst_content_h > 0:
            dst_pixel_y = dst_top_inset + v_content * dst_content_h
        else:
            dst_pixel_y = norm_y * dst_h

        # Map horizontal directly (width is full-screen on both phones)
        dst_pixel_x = norm_x * dst_w

        # Handle destination rotation if applicable
        norm_dst_x = dst_pixel_x / dst_w
        norm_dst_y = dst_pixel_y / dst_h
        if dst_orientation == 90:
            norm_dst_x, norm_dst_y = norm_dst_y, 1.0 - norm_dst_x
        elif dst_orientation == 180:
            norm_dst_x, norm_dst_y = 1.0 - norm_dst_x, 1.0 - norm_dst_y
        elif dst_orientation == 270:
            norm_dst_x, norm_dst_y = 1.0 - norm_dst_y, norm_dst_x

        final_x = int(round(norm_dst_x * dst_w))
        final_y = int(round(norm_dst_y * dst_h))

        return max(0, min(dst_w - 1, final_x)), max(0, min(dst_h - 1, final_y))

    @staticmethod
    def classify_gesture(
        start_x: float, start_y: float, end_x: float, end_y: float, duration_ms: float
    ) -> str:
        """Classifies a gesture given start/end normalized coords and duration in ms."""
        dist = math.hypot(end_x - start_x, end_y - start_y)
        # Dist threshold: 0.03 normalized screen (~30px on 1000px screen)
        if dist >= 0.03:
            return "swipe"
        if duration_ms >= 500:
            return "longpress"
        return "tap"
