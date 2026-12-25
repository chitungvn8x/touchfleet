# src/ui/phone_layout.py
"""Pure geometry for placing phone cards side by side. No Qt here, so it is easy to test.

A "unit" is the video height of a normal (not zoomed) phone. A zoomed phone is `k` units tall.
"""
from typing import List, Optional, Sequence, Tuple

CARD_CHROME_W = 12   # card padding + border around the video, left + right
CARD_CHROME_H = 68   # card title row, footer row and padding
GAP = 4              # between cards
MARGIN = 4           # between the outermost cards and the window edge
ZOOM_FACTOR = 1.3
MAX_ZOOM_RATIO = 2.2

Rect = Tuple[int, int, int, int]


def split_rows(n: int, rows: int) -> List[range]:
    cols = -(-n // max(1, rows))
    return [range(i, min(n, i + cols)) for i in range(0, n, cols)] if n else []


def _mult(i: int, zoom_idx: Optional[int], k: float) -> float:
    return k if i == zoom_idx else 1.0


def fit_unit(aspects: Sequence[float], rows: int, max_w: float, max_h: float,
             zoom_idx: Optional[int] = None, k: float = 1.0) -> float:
    """Largest unit for which every card fits in max_w x max_h."""
    lines = split_rows(len(aspects), rows)
    if not lines:
        return 0.0
    unit_w = min(
        (max_w - 2 * MARGIN - (len(r) - 1) * GAP - len(r) * CARD_CHROME_W)
        / sum(aspects[i] * _mult(i, zoom_idx, k) for i in r)
        for r in lines
    )
    free_h = max_h - 2 * MARGIN - (len(lines) - 1) * GAP - len(lines) * CARD_CHROME_H
    unit_h = free_h / sum(max(_mult(i, zoom_idx, k) for i in r) for r in lines)
    return max(1.0, min(unit_w, unit_h))


def fit_whole(aspects: Sequence[float], rows: int, max_w: float, max_h: float,
              zoom_idx: Optional[int] = None, k: float = 1.0) -> int:
    """Like fit_unit, but the largest whole-pixel unit, so refitting a hugging window is stable."""
    unit = max(1, int(fit_unit(aspects, rows, max_w, max_h, zoom_idx, k)))
    for _ in range(4):
        _, w, h = place(aspects, rows, unit + 1, zoom_idx, k)
        if w > max_w or h > max_h:
            break
        unit += 1
    return unit


def best_rows(aspects: Sequence[float], max_w: float, max_h: float) -> int:
    """Row count giving the largest phones; a single row wins unless wrapping is clearly better."""
    best, best_u = 1, fit_unit(aspects, 1, max_w, max_h)
    for rows in range(2, len(aspects) + 1):
        u = fit_unit(aspects, rows, max_w, max_h)
        if u > best_u * 1.15:
            best, best_u = rows, u
    return best


def zoom_ratio(aspects: Sequence[float], rows: int, zoom_idx: int, base: float, max_w: float, max_h: float) -> float:
    """Ratio zoomed/normal that makes the zoomed phone 30% taller than `base`.

    When there is no spare room the other phones give way (ratio above 1.3) instead of being covered.
    """
    best_k, best_z = ZOOM_FACTOR, 0.0
    k = ZOOM_FACTOR
    while k <= MAX_ZOOM_RATIO:
        z = k * min(base, fit_unit(aspects, rows, max_w, max_h, zoom_idx, k))
        if z > best_z + 0.5:
            best_k, best_z = k, z
        if z >= ZOOM_FACTOR * base - 0.5:
            break
        k += 0.01
    return best_k


def place(aspects: Sequence[float], rows: int, unit: float,
          zoom_idx: Optional[int] = None, k: float = 1.0) -> Tuple[List[Rect], int, int]:
    """Returns (video-inclusive card rects, content width, content height); rows are centred."""
    lines = split_rows(len(aspects), rows)
    sizes = []
    for i, a in enumerate(aspects):
        h = int(unit * _mult(i, zoom_idx, k))
        sizes.append((int(h * a) + CARD_CHROME_W, h + CARD_CHROME_H))
    widths = [sum(sizes[i][0] for i in r) + (len(r) - 1) * GAP for r in lines]
    total_w = max(widths, default=0) + 2 * MARGIN
    rects: List[Rect] = []
    y = MARGIN
    for r, w in zip(lines, widths):
        x = (total_w - w) // 2
        for i in r:
            rects.append((x, y, sizes[i][0], sizes[i][1]))
            x += sizes[i][0] + GAP
        y += max(sizes[i][1] for i in r) + GAP
    return rects, total_w, y - GAP + MARGIN if lines else 2 * MARGIN
