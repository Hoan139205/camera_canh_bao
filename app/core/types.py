"""Kiểu dữ liệu dùng chung giữa detector, tracker, pipeline và worker."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

COCO_KEYPOINT_NAMES: list[str] = [
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
]

KP_INDEX: dict[str, int] = {name: i for i, name in enumerate(COCO_KEYPOINT_NAMES)}

SKELETON_EDGES: list[tuple[int, int]] = [
    (5, 7),
    (7, 9),
    (6, 8),
    (8, 10),
    (5, 6),
    (5, 11),
    (6, 12),
    (11, 12),
    (11, 13),
    (13, 15),
    (12, 14),
    (14, 16),
    (0, 1),
    (0, 2),
    (1, 3),
    (2, 4),
    (0, 5),
    (0, 6),
]

KP_CONF_MIN = 0.35


@dataclass
class Detection:
    """Một đối tượng thô từ detector."""

    box: tuple[float, float, float, float]
    score: float
    label: str
    keypoints: np.ndarray | None = None  # (17, 2) toạ độ pixel
    kp_conf: np.ndarray | None = None  # (17,)

    @property
    def width(self) -> float:
        return max(0.0, self.box[2] - self.box[0])

    @property
    def height(self) -> float:
        return max(0.0, self.box[3] - self.box[1])

    @property
    def center(self) -> tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)


@dataclass
class Track:
    """Đối tượng đã được gán ID bởi tracker (ByteTrack-lite)."""

    track_id: int
    label: str
    box: tuple[float, float, float, float]
    score: float
    keypoints: np.ndarray | None = None
    kp_conf: np.ndarray | None = None
    age: int = 0
    velocity: tuple[float, float] = (0.0, 0.0)

    @property
    def width(self) -> float:
        return max(0.0, self.box[2] - self.box[0])

    @property
    def height(self) -> float:
        return max(0.0, self.box[3] - self.box[1])

    @property
    def center(self) -> tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2.0, (self.box[1] + self.box[3]) / 2.0)

    @property
    def bottom_center(self) -> tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2.0, self.box[3])

    def keypoint(self, name: str, min_conf: float = KP_CONF_MIN) -> tuple[float, float] | None:
        if self.keypoints is None:
            return None
        idx = KP_INDEX.get(name)
        if idx is None:
            return None
        if self.kp_conf is not None and float(self.kp_conf[idx]) < min_conf:
            return None
        x, y = self.keypoints[idx]
        return (float(x), float(y))

    @property
    def foot_point(self) -> tuple[float, float]:
        """Trọng tâm bàn chân: trung điểm 2 cổ chân, fallback đáy bbox."""
        left = self.keypoint("left_ankle")
        right = self.keypoint("right_ankle")
        if left and right:
            return ((left[0] + right[0]) / 2.0, (left[1] + right[1]) / 2.0)
        if left:
            return left
        if right:
            return right
        return self.bottom_center

    @property
    def nose(self) -> tuple[float, float] | None:
        return self.keypoint("nose")

    def wrists(self) -> list[tuple[float, float]]:
        points = []
        for name in ("left_wrist", "right_wrist"):
            kp = self.keypoint(name)
            if kp:
                points.append(kp)
        return points

    @property
    def has_pose(self) -> bool:
        return self.keypoints is not None


@dataclass
class Alert:
    """Một sự kiện cảnh báo gửi tới UI/Telegram."""

    camera_id: str
    camera_name: str
    pipeline: str
    level: str  # info | warning | critical
    title: str
    message: str
    snapshot: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Highlight:
    """Hình vẽ phụ do pipeline sinh ra để UI vẽ lên video."""

    kind: str  # circle | line | label
    points: list[tuple[float, float]] = field(default_factory=list)
    radius_px: float = 0.0
    color: str = "#FF5D5D"
    text: str = ""
