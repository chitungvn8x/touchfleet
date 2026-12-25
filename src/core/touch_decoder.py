# src/core/touch_decoder.py
import time
import math
from typing import Optional, Dict, List

class TouchSlot:
    def __init__(self, slot_id: int):
        self.slot_id = slot_id
        self.tracking_id = -1
        self.last_tracking_id = -1
        self.raw_x = -1
        self.raw_y = -1
        self.is_down = False
        self.start_time = 0.0
        self.start_x = -1
        self.start_y = -1
        self.last_x = -1
        self.last_y = -1

class TouchEvent:
    def __init__(
        self,
        action: str,
        slot: int,
        norm_x: float,
        norm_y: float,
        timestamp: float,
        duration_ms: float = 0.0,
        start_norm_x: float = 0.0,
        start_norm_y: float = 0.0,
        end_norm_x: float = 0.0,
        end_norm_y: float = 0.0,
        gesture: str = "tap"
    ):
        self.action = action  # "DOWN", "MOVE", "UP"
        self.slot = slot
        self.norm_x = norm_x
        self.norm_y = norm_y
        self.timestamp = timestamp
        self.duration_ms = duration_ms
        self.start_norm_x = start_norm_x if start_norm_x != 0.0 else norm_x
        self.start_norm_y = start_norm_y if start_norm_y != 0.0 else norm_y
        self.end_norm_x = end_norm_x if end_norm_x != 0.0 else norm_x
        self.end_norm_y = end_norm_y if end_norm_y != 0.0 else norm_y
        self.gesture = gesture  # "tap", "swipe", "longpress"

    def __repr__(self):
        return f"TouchEvent({self.action}, slot={self.slot}, x={self.norm_x:.3f}, y={self.norm_y:.3f}, gesture={self.gesture}, dur={self.duration_ms:.1f}ms)"

class TouchDecoder:
    """Decodes Linux evdev / getevent -lt stream into normalized TouchEvents."""
    def __init__(
        self,
        min_x: int = 0,
        max_x: int = 4095,
        min_y: int = 0,
        max_y: int = 4095,
        target_device_node: Optional[str] = None
    ):
        self.min_x = min_x
        self.max_x = max(1, max_x)
        self.min_y = min_y
        self.max_y = max(1, max_y)
        self.target_device_node = target_device_node

        self.slots: Dict[int, TouchSlot] = {0: TouchSlot(0)}
        self.current_slot = 0
        self.dirty_slots = set()

    def set_bounds(self, min_x: int, max_x: int, min_y: int, max_y: int):
        self.min_x = min_x
        self.max_x = max(1, max_x)
        self.min_y = min_y
        self.max_y = max(1, max_y)

    def process_line(self, line: str) -> List[TouchEvent]:
        """Parses a single line of getevent -lt. Returns list of events generated on SYN_REPORT."""
        line = line.strip()
        if not line:
            return []

        # Example: [   12345.678901] /dev/input/event2: EV_ABS ABS_MT_POSITION_X 000001f4
        # Or: /dev/input/event2: EV_ABS       ABS_MT_POSITION_X    000001f4
        # Or when getevent targets a single device node (prefix omitted by getevent):
        # [   12345.678901] EV_ABS       ABS_MT_POSITION_X    000001f4
        # EV_ABS       ABS_MT_POSITION_X    000001f4
        parts = line.split()
        if len(parts) < 3:
            return []

        # Find event type and code
        # Look for EV_ABS or EV_SYN
        try:
            ev_idx = -1
            for idx, p in enumerate(parts):
                if p.startswith("EV_"):
                    ev_idx = idx
                    break
            if ev_idx == -1 or ev_idx + 2 >= len(parts):
                return []

            device_node = None
            if ev_idx > 0:
                prev_token = parts[ev_idx - 1]
                if "/dev/" in prev_token or "event" in prev_token:
                    device_node = prev_token.rstrip(":")

            if self.target_device_node and device_node:
                t_base = self.target_device_node.split("/")[-1]
                d_base = device_node.split("/")[-1]
                if self.target_device_node not in device_node and device_node not in self.target_device_node and t_base != d_base:
                    return []

            ev_type = parts[ev_idx]
            ev_code = parts[ev_idx + 1]
            raw_val_str = parts[ev_idx + 2]

            # Parse value (hex or int, signed 32-bit)
            try:
                val = int(raw_val_str, 16)
                if val >= 0x80000000:
                    val -= 0x100000000
            except ValueError:
                val = int(raw_val_str)
        except Exception:
            return []

        events: List[TouchEvent] = []
        now = time.time()

        if ev_type == "EV_ABS":
            if ev_code == "ABS_MT_SLOT":
                self.current_slot = val
                if self.current_slot not in self.slots:
                    self.slots[self.current_slot] = TouchSlot(self.current_slot)
            else:
                slot = self.slots.setdefault(self.current_slot, TouchSlot(self.current_slot))
                if ev_code == "ABS_MT_TRACKING_ID":
                    slot.tracking_id = val
                    self.dirty_slots.add(self.current_slot)
                elif ev_code in ("ABS_MT_POSITION_X", "ABS_X"):
                    slot.raw_x = val
                    self.dirty_slots.add(self.current_slot)
                elif ev_code in ("ABS_MT_POSITION_Y", "ABS_Y"):
                    slot.raw_y = val
                    self.dirty_slots.add(self.current_slot)

        elif ev_type == "EV_SYN" and ev_code == "SYN_REPORT":
            for s_id in list(self.dirty_slots):
                slot = self.slots[s_id]
                # Convert coordinates to normalized
                nx = max(0.0, min(1.0, (slot.raw_x - self.min_x) / (self.max_x - self.min_x))) if slot.raw_x >= 0 else 0.0
                ny = max(0.0, min(1.0, (slot.raw_y - self.min_y) / (self.max_y - self.min_y))) if slot.raw_y >= 0 else 0.0

                if slot.tracking_id != -1 and not slot.is_down:
                    # Touch DOWN
                    slot.is_down = True
                    slot.start_time = now
                    slot.start_x = nx
                    slot.start_y = ny
                    slot.last_x = nx
                    slot.last_y = ny
                    slot.last_tracking_id = slot.tracking_id
                    events.append(TouchEvent("DOWN", s_id, nx, ny, now))

                elif slot.tracking_id != -1 and slot.is_down:
                    # Check if tracking_id changed without an explicit UP (contact changed)
                    if getattr(slot, "last_tracking_id", -1) != -1 and slot.tracking_id != slot.last_tracking_id:
                        # Synthesize UP for previous contact
                        dur = (now - slot.start_time) * 1000.0
                        start_x = slot.start_x if slot.start_x >= 0 else slot.last_x
                        start_y = slot.start_y if slot.start_y >= 0 else slot.last_y
                        end_x = slot.last_x
                        end_y = slot.last_y
                        dist = math.hypot(end_x - start_x, end_y - start_y)
                        gesture = "swipe" if dist >= 0.03 else ("longpress" if dur >= 500 else "tap")
                        events.append(TouchEvent(
                            "UP", s_id, end_x, end_y, now,
                            duration_ms=dur, start_norm_x=start_x, start_norm_y=start_y,
                            end_norm_x=end_x, end_norm_y=end_y, gesture=gesture
                        ))
                        # Start new contact
                        slot.start_time = now
                        slot.start_x = nx
                        slot.start_y = ny
                        slot.last_x = nx
                        slot.last_y = ny
                        slot.last_tracking_id = slot.tracking_id
                        events.append(TouchEvent("DOWN", s_id, nx, ny, now))
                    else:
                        # Touch MOVE (if changed)
                        if abs(nx - slot.last_x) > 0.001 or abs(ny - slot.last_y) > 0.001:
                            slot.last_x = nx
                            slot.last_y = ny
                            events.append(TouchEvent("MOVE", s_id, nx, ny, now))

                elif slot.tracking_id == -1 and slot.is_down:
                    # Touch UP
                    slot.is_down = False
                    slot.last_tracking_id = -1
                    dur = (now - slot.start_time) * 1000.0
                    start_x = slot.start_x if slot.start_x >= 0 else slot.last_x
                    start_y = slot.start_y if slot.start_y >= 0 else slot.last_y
                    end_x = slot.last_x
                    end_y = slot.last_y

                    dist = math.hypot(end_x - start_x, end_y - start_y)
                    if dist >= 0.03:
                        gesture = "swipe"
                    elif dur >= 500:
                        gesture = "longpress"
                    else:
                        gesture = "tap"

                    events.append(TouchEvent(
                        "UP", s_id, end_x, end_y, now,
                        duration_ms=dur,
                        start_norm_x=start_x,
                        start_norm_y=start_y,
                        end_norm_x=end_x,
                        end_norm_y=end_y,
                        gesture=gesture
                    ))
                    # NOTE: Do NOT reset raw_x and raw_y to -1! Linux evdev retains
                    # absolute axes across reports if they didn't change!

            self.dirty_slots.clear()

        elif ev_type == "EV_SYN" and ev_code == "SYN_DROPPED":
            for slot in self.slots.values():
                slot.is_down = False
                slot.tracking_id = -1
                slot.last_tracking_id = -1
            self.dirty_slots.clear()

        return events
