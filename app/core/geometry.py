"""Hình học vùng ROI: polygon, khoảng cách, quy đổi pixel -> mét.

Ưu tiên Shapely (nếu đã cài) để tính điểm nằm trong đa giác và khoảng cách
tới biên; nếu thiếu Shapely vẫn chạy được nhờ cài đặt dự phòng thuần Python.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np

try:  # pragma: no cover - phụ thuộc môi trường
    from shapely.geometry import Point as _ShapelyPoint
    from shapely.geometry import Polygon as _ShapelyPolygon

    HAVE_SHAPELY = True
except Exception:  # pragma: no cover
    HAVE_SHAPELY = False


def to_pixels(
    points_norm: Sequence[Sequence[float]], width: int, height: int
) -> np.ndarray:
    """Chuyển toạ độ chuẩn hoá 0..1 sang pixel."""
    return np.array(
        [[float(x) * width, float(y) * height] for x, y in points_norm], dtype=float
    )


def to_normalized(points_px: Iterable[Sequence[float]], width: int, height: int) -> list[list[float]]:
    """Chuyển toạ độ pixel sang chuẩn hoá 0..1."""
    if width <= 0 or height <= 0:
        return []
    return [
        [min(1.0, max(0.0, float(x) / width)), min(1.0, max(0.0, float(y) / height))]
        for x, y in points_px
    ]


def _segment_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    abx, aby = bx - ax, by - ay
    denom = abx * abx + aby * aby
    if denom <= 1e-9:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * abx + (py - ay) * aby) / denom))
    cx, cy = ax + t * abx, ay + t * aby
    return math.hypot(px - cx, py - cy)


def _ray_contains(points: np.ndarray, px: float, py: float) -> bool:
    """Thuật toán ray casting."""
    inside = False
    n = len(points)
    j = n - 1
    for i in range(n):
        xi, yi = points[i]
        xj, yj = points[j]
        if (yi > py) != (yj > py):
            x_int = (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi
            if px < x_int:
                inside = not inside
        j = i
    return inside


class ZoneShape:
    """Đa giác vùng ROI theo toạ độ pixel."""

    def __init__(self, points_px: Sequence[Sequence[float]]) -> None:
        self.points = np.asarray(points_px, dtype=float).reshape(-1, 2)
        self.valid = len(self.points) >= 3
        self._polygon = None
        if self.valid and HAVE_SHAPELY:
            poly = _ShapelyPolygon(self.points)
            if not poly.is_valid:
                poly = poly.buffer(0)
            if poly.is_empty:
                self.valid = False
            else:
                self._polygon = poly

    # -- truy vấn ---------------------------------------------------
    def contains(self, point: tuple[float, float]) -> bool:
        if not self.valid:
            return False
        x, y = float(point[0]), float(point[1])
        if self._polygon is not None:
            return bool(self._polygon.contains(_ShapelyPoint(x, y)))
        return _ray_contains(self.points, x, y)

    def distance(self, point: tuple[float, float]) -> float:
        """Khoảng cách (pixel) tới vùng; 0 nếu điểm nằm trong vùng."""
        if not self.valid:
            return float("inf")
        x, y = float(point[0]), float(point[1])
        if self._polygon is not None:
            if self._polygon.contains(_ShapelyPoint(x, y)):
                return 0.0
            return float(self._polygon.exterior.distance(_ShapelyPoint(x, y)))
        if _ray_contains(self.points, x, y):
            return 0.0
        n = len(self.points)
        return min(
            _segment_distance(
                x,
                y,
                self.points[i][0],
                self.points[i][1],
                self.points[(i + 1) % n][0],
                self.points[(i + 1) % n][1],
            )
            for i in range(n)
        )

    def buffer(self, meters_px: float) -> "ZoneShape":
        """Trả về vùng mở rộng (dùng để kiểm tra 'cách biên < X m')."""
        if not self.valid or self._polygon is None:
            return self
        buffered = self._polygon.buffer(meters_px)
        if buffered.is_empty:
            return self
        coords = list(buffered.exterior.coords)[:-1]
        return ZoneShape(coords)

    @property
    def area(self) -> float:
        if not self.valid:
            return 0.0
        n = len(self.points)
        total = 0.0
        for i in range(n):
            x1, y1 = self.points[i]
            x2, y2 = self.points[(i + 1) % n]
            total += x1 * y2 - x2 * y1
        return abs(total) / 2.0


# -- quy đổi đơn vị -------------------------------------------------


def meters_per_pixel(person_height_px: float, real_height_m: float) -> float:
    """Tỷ lệ mét/pixel ước lượng từ chiều cao người (khung xương/bbox)."""
    if person_height_px <= 1.0 or real_height_m <= 0:
        return 0.0
    return float(real_height_m) / float(person_height_px)


def pixel_distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def distance_m(
    a: tuple[float, float], b: tuple[float, float], m_per_px: float
) -> float:
    return pixel_distance(a, b) * max(m_per_px, 1e-9)


def point_in_box(
    point: tuple[float, float],
    box: tuple[float, float, float, float],
    margin_px: float = 0.0,
) -> bool:
    x, y = point
    return (
        box[0] - margin_px <= x <= box[2] + margin_px
        and box[1] - margin_px <= y <= box[3] + margin_px
    )


def box_distance(
    point: tuple[float, float], box: tuple[float, float, float, float]
) -> float:
    """Khoảng cách từ điểm tới hình chữ nhật (0 nếu nằm trong)."""
    x, y = point
    dx = max(box[0] - x, 0.0, x - box[2])
    dy = max(box[1] - y, 0.0, y - box[3])
    return math.hypot(dx, dy)


def iou(a: Sequence[float], b: Sequence[float]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0
