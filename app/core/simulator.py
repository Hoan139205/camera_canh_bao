"""Sinh cảnh mô phỏng + ground-truth detection (chạy không cần model/video).

Dùng cho chế độ "Mô phỏng" trong ứng dụng và cho bộ smoke-test headless:
mỗi luồng có một kịch bản riêng (trẻ leo ban công, mưa, giờ uống thuốc).
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from .types import Detection

WALL = (148, 156, 166)
FLOOR = (88, 92, 100)
SHIRT_ADULT = (120, 90, 60)
SHIRT_CHILD = (70, 150, 200)
SHIRT_ELDER = (150, 120, 150)


def _lerp(a: float, b: float, t: float) -> float:
    t = max(0.0, min(1.0, t))
    return a + (b - a) * t


def _person_keypoints(
    cx: float,
    foot_y: float,
    height: float,
    *,
    lean: float = 0.0,
    wrist_left: tuple[float, float] | None = None,
    wrist_right: tuple[float, float] | None = None,
) -> np.ndarray:
    """Sinh 17 keypoint COCO cho một người đứng."""
    kp = np.zeros((17, 2), dtype=float)
    top = foot_y - height
    shoulder_w = height * 0.105
    neck_x = cx + lean * height * 0.20
    neck_y = top + height * 0.21
    hip_x = cx + lean * height * 0.12
    hip_y = top + height * 0.53
    head_x = cx + lean * height * 0.30
    head_y = top + height * 0.10
    head_r = height * 0.075

    kp[0] = (head_x, head_y + head_r * 0.35)
    kp[1] = (head_x - head_r * 0.35, head_y)
    kp[2] = (head_x + head_r * 0.35, head_y)
    kp[3] = (head_x - head_r * 0.75, head_y + head_r * 0.25)
    kp[4] = (head_x + head_r * 0.75, head_y + head_r * 0.25)
    kp[5] = (neck_x - shoulder_w, neck_y)
    kp[6] = (neck_x + shoulder_w, neck_y)
    kp[11] = (hip_x - shoulder_w * 0.75, hip_y)
    kp[12] = (hip_x + shoulder_w * 0.75, hip_y)
    kp[13] = (hip_x - shoulder_w * 0.70, top + height * 0.74)
    kp[14] = (hip_x + shoulder_w * 0.70, top + height * 0.74)
    kp[15] = (cx - height * 0.035, foot_y)
    kp[16] = (cx + height * 0.035, foot_y)

    left_elbow = (kp[5][0] - height * 0.02, top + height * 0.35)
    right_elbow = (kp[6][0] + height * 0.02, top + height * 0.35)
    left_wrist = (left_elbow[0], top + height * 0.49)
    right_wrist = (right_elbow[0], top + height * 0.49)

    if wrist_left is not None:
        left_wrist = (float(wrist_left[0]), float(wrist_left[1]))
        left_elbow = (
            (kp[5][0] + left_wrist[0]) / 2.0,
            (kp[5][1] + left_wrist[1]) / 2.0,
        )
    if wrist_right is not None:
        right_wrist = (float(wrist_right[0]), float(wrist_right[1]))
        right_elbow = (
            (kp[6][0] + right_wrist[0]) / 2.0,
            (kp[6][1] + right_wrist[1]) / 2.0,
        )

    kp[7] = left_elbow
    kp[9] = left_wrist
    kp[8] = right_elbow
    kp[10] = right_wrist
    return kp


def _draw_person(frame: np.ndarray, kp: np.ndarray, shirt: tuple[int, int, int]) -> None:
    pts = kp.astype(int)
    height = float(max(pts[:, 1].max() - pts[:, 1].min(), 10))
    thick = max(4, int(height * 0.058))
    skin = (176, 202, 226)
    head_r = max(6, int(np.hypot(*(kp[3] - kp[4])) * 0.55))
    head_center = (int(kp[0][0]), int(kp[0][1] - head_r * 0.3))

    cv2.circle(frame, head_center, head_r, skin, -1, cv2.LINE_AA)

    shoulder_mid = (kp[5] + kp[6]) / 2.0
    hip_mid = (kp[11] + kp[12]) / 2.0
    cv2.line(frame, tuple(shoulder_mid.astype(int)), tuple(hip_mid.astype(int)), shirt, int(thick * 2.1), cv2.LINE_AA)
    cv2.line(frame, tuple(kp[5].astype(int)), tuple(kp[11].astype(int)), shirt, thick, cv2.LINE_AA)
    cv2.line(frame, tuple(kp[6].astype(int)), tuple(kp[12].astype(int)), shirt, thick, cv2.LINE_AA)

    for elbow, wrist in ((7, 9), (8, 10)):
        cv2.line(frame, tuple(kp[elbow].astype(int)), tuple(kp[wrist].astype(int)), skin, thick, cv2.LINE_AA)
    for shoulder, elbow in ((5, 7), (6, 8)):
        cv2.line(frame, tuple(kp[shoulder].astype(int)), tuple(kp[elbow].astype(int)), shirt, thick, cv2.LINE_AA)

    for knee, ankle in ((13, 15), (14, 16)):
        cv2.line(frame, tuple(kp[knee].astype(int)), tuple(kp[ankle].astype(int)), (70, 74, 82), thick, cv2.LINE_AA)
    for hip, knee in ((11, 13), (12, 14)):
        cv2.line(frame, tuple(kp[hip].astype(int)), tuple(kp[knee].astype(int)), (70, 74, 82), thick, cv2.LINE_AA)

    for ankle in (15, 16):
        cv2.circle(frame, tuple(kp[ankle].astype(int)), max(3, thick // 2), (40, 40, 45), -1, cv2.LINE_AA)


def _detection_from_kp(kp: np.ndarray, label: str, score: float = 0.92) -> Detection:
    xs, ys = kp[:, 0], kp[:, 1]
    pad_x = (xs.max() - xs.min()) * 0.06 + 3
    pad_y = (ys.max() - ys.min()) * 0.04 + 3
    box = (
        float(xs.min() - pad_x),
        float(ys.min() - pad_y),
        float(xs.max() + pad_x),
        float(ys.max() + pad_y),
    )
    return Detection(
        box=box,
        score=score,
        label=label,
        keypoints=kp.copy(),
        kp_conf=np.ones(17, dtype=float),
    )


class SceneSimulator:
    """Kịch bản mô phỏng theo từng pipeline."""

    def __init__(self, kind: str, width: int = 960, height: int = 540) -> None:
        self.kind = kind if kind in {"child", "rain", "medicine"} else "child"
        self.width = width
        self.height = height
        self._rng = np.random.default_rng(7)

    # ------------------------------------------------------------------
    def step(self, t: float) -> tuple[np.ndarray, list[Detection]]:
        if self.kind == "rain":
            return self._rain_scene(t)
        if self.kind == "medicine":
            return self._medicine_scene(t)
        return self._child_scene(t)

    # ------------------------------------------------------------------
    def _base_room(self) -> np.ndarray:
        frame = np.zeros((self.height, self.width, 3), np.uint8)
        frame[:, :] = WALL
        floor_y = int(self.height * 0.80)
        frame[floor_y:, :] = FLOOR
        cv2.line(
            frame,
            (0, floor_y),
            (self.width, floor_y),
            (60, 64, 70),
            3,
            cv2.LINE_AA,
        )
        return frame

    def _caption(self, frame: np.ndarray, text: str, raining: bool = False) -> None:
        cv2.rectangle(frame, (0, 0), (self.width, 34), (28, 32, 38), -1)
        cv2.putText(
            frame,
            text,
            (14, 23),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (200, 220, 235),
            1,
            cv2.LINE_AA,
        )
        if raining:
            cv2.putText(
                frame,
                "RAIN",
                (self.width - 80, 24),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (120, 200, 255),
                2,
                cv2.LINE_AA,
            )

    # ------------------------------------------------------------------
    def _child_scene(self, t: float) -> tuple[np.ndarray, list[Detection]]:
        w, h = self.width, self.height
        frame = self._base_room()
        self._caption(frame, "SIMULATION - child on balcony")

        # Lan can ban công bên phải (khu vực nguy hiểm)
        rz_x1, rz_y1 = int(w * 0.60), int(h * 0.30)
        rz_x2, rz_y2 = int(w * 0.985), int(h * 0.93)
        cv2.rectangle(frame, (rz_x1, rz_y1), (rz_x2, rz_y2), (120, 130, 140), -1)
        for i in range(7):
            x = rz_x1 + int((rz_x2 - rz_x1) * i / 6)
            cv2.line(frame, (x, rz_y1), (x, rz_y2), (78, 82, 90), 5, cv2.LINE_AA)
        cv2.line(frame, (rz_x1, rz_y1 + 6), (rz_x2, rz_y1 + 6), (76, 80, 88), 10, cv2.LINE_AA)
        cv2.line(
            frame,
            (rz_x1, int(h * 0.55)),
            (rz_x2, int(h * 0.55)),
            (76, 80, 88),
            8,
            cv2.LINE_AA,
        )

        detections: list[Detection] = []

        # Trẻ đi lại, tiến sát lan can (vào vùng nguy hiểm)
        phase = (math.sin(t * 0.20) + 1.0) / 2.0
        child_x = w * _lerp(0.34, 0.86, phase)
        child_h = h * 0.31
        child_foot = h * 0.90
        child_kp = _person_keypoints(
            child_x,
            child_foot,
            child_h,
            lean=math.sin(t * 0.6) * 0.25,
        )
        _draw_person(frame, child_kp, SHIRT_CHILD)
        detections.append(_detection_from_kp(child_kp, "child"))

        # Người giám hộ: có thể ở gần, ở xa, hoặc vắng mặt
        guardian_cycle = t % 38.0
        if guardian_cycle < 30.0:
            near = guardian_cycle < 13.0
            adult_h = h * 0.46
            adult_foot = h * 0.93
            if near:
                adult_x = max(w * 0.12, child_x - h * 0.33)
            else:
                adult_x = w * 0.12
            adult_kp = _person_keypoints(
                adult_x,
                adult_foot,
                adult_h,
                lean=0.05 if not near else -0.05,
            )
            _draw_person(frame, adult_kp, SHIRT_ADULT)
            detections.append(_detection_from_kp(adult_kp, "adult"))

        return frame, detections

    # ------------------------------------------------------------------
    def _rain_scene(self, t: float) -> tuple[np.ndarray, list[Detection]]:
        w, h = self.width, self.height
        raining = (t % 40.0) >= 18.0
        frame = np.zeros((h, w, 3), np.uint8)

        sky_h = int(h * 0.55)
        if raining:
            frame[:sky_h, :] = (62, 66, 72)
            self._draw_clouds(frame, dark=True)
        else:
            top = np.array([205, 185, 150], dtype=float)
            bottom = np.array([235, 222, 200], dtype=float)
            for y in range(sky_h):
                ratio = y / max(1, sky_h - 1)
                frame[y, :] = (top * (1 - ratio) + bottom * ratio).astype(np.uint8)
            self._draw_clouds(frame, dark=False)

        frame[sky_h:, :] = (96, 118, 92)
        cv2.line(frame, (0, sky_h), (w, sky_h), (70, 88, 68), 3, cv2.LINE_AA)

        # Giàn phơi + quần áo trong Drying_Zone
        line_y = int(h * 0.19)
        cv2.line(frame, (int(w * 0.08), line_y), (int(w * 0.68), line_y), (150, 150, 150), 4, cv2.LINE_AA)
        cv2.line(frame, (int(w * 0.08), line_y), (int(w * 0.08), int(h * 0.62)), (110, 115, 122), 6, cv2.LINE_AA)
        cv2.line(frame, (int(w * 0.68), line_y), (int(w * 0.68), int(h * 0.62)), (110, 115, 122), 6, cv2.LINE_AA)

        detections: list[Detection] = []
        clothes_count = 3 if (t % 60.0) < 45.0 else 0
        palette = [(190, 170, 90), (150, 90, 190), (90, 160, 210)]
        for i in range(clothes_count):
            cx = int(w * (0.16 + 0.15 * i))
            top_y = line_y + 12
            body_h = int(h * 0.24)
            body_w = int(w * 0.075)
            color = palette[i % len(palette)]
            cv2.rectangle(
                frame,
                (cx - body_w // 2, top_y + 12),
                (cx + body_w // 2, top_y + body_h),
                color,
                -1,
            )
            cv2.line(frame, (cx, top_y - 6), (cx, top_y + 12), (200, 200, 200), 2, cv2.LINE_AA)
            cv2.line(
                frame,
                (cx - body_w // 2, top_y + 12),
                (cx + body_w // 2, top_y + 12),
                (210, 210, 210),
                3,
                cv2.LINE_AA,
            )
            box = (
                float(cx - body_w // 2),
                float(top_y + 10),
                float(cx + body_w // 2),
                float(top_y + body_h),
            )
            detections.append(
                Detection(box=box, score=0.88, label="clothes_hanging")
            )

        if raining:
            self._draw_rain(frame)

        self._caption(frame, "SIMULATION - drying yard", raining=raining)
        return frame, detections

    def _draw_clouds(self, frame: np.ndarray, dark: bool) -> None:
        color = (80, 84, 92) if dark else (225, 225, 228)
        for cx, cy, r in (
            (0.20, 0.12, 0.10),
            (0.30, 0.15, 0.13),
            (0.50, 0.10, 0.09),
            (0.78, 0.14, 0.12),
        ):
            cv2.circle(
                frame,
                (int(self.width * cx), int(self.height * cy)),
                int(self.width * r),
                color,
                -1,
                cv2.LINE_AA,
            )

    def _draw_rain(self, frame: np.ndarray) -> None:
        h, w = frame.shape[:2]
        overlay = frame.copy()
        for _ in range(220):
            x = int(self._rng.integers(0, w))
            y = int(self._rng.integers(0, h))
            cv2.line(
                overlay,
                (x, y),
                (x - 4, y + 16),
                (200, 215, 230),
                1,
                cv2.LINE_AA,
            )
        cv2.addWeighted(overlay, 0.55, frame, 0.45, 0, frame)
        # Bầu trời u ám: giảm sáng toàn khung để thuật toán độ sáng nhận ra mưa
        frame[:] = (frame.astype(np.float32) * 0.70).astype(np.uint8)

    # ------------------------------------------------------------------
    def _medicine_scene(self, t: float) -> tuple[np.ndarray, list[Detection]]:
        w, h = self.width, self.height
        frame = self._base_room()
        self._caption(frame, "SIMULATION - medicine table")

        # Bàn uống nước
        table_y = int(h * 0.70)
        cv2.rectangle(frame, (int(w * 0.26), table_y), (int(w * 0.80), int(h * 0.78)), (120, 96, 74), -1)
        cv2.rectangle(frame, (int(w * 0.30), int(h * 0.78)), (int(w * 0.32), h), (95, 76, 58), -1)
        cv2.rectangle(frame, (int(w * 0.74), int(h * 0.78)), (int(w * 0.76), h), (95, 76, 58), -1)

        box_w, box_h = int(w * 0.075), int(h * 0.10)
        box_center = (int(w * 0.38), table_y - box_h // 2)
        medicine_box = (
            box_center[0] - box_w // 2,
            box_center[1] - box_h // 2,
            box_center[0] + box_w // 2,
            box_center[1] + box_h // 2,
        )
        cv2.rectangle(frame, medicine_box[:2], medicine_box[2:], (235, 235, 240), -1)
        cv2.rectangle(frame, medicine_box[:2], medicine_box[2:], (170, 170, 180), 2)
        cv2.line(
            frame,
            (box_center[0] - 10, box_center[1]),
            (box_center[0] + 10, box_center[1]),
            (60, 60, 200),
            4,
        )
        cv2.line(
            frame,
            (box_center[0], box_center[1] - 10),
            (box_center[0], box_center[1] + 10),
            (60, 60, 200),
            4,
        )

        # Người cao tuổi đứng sau bàn
        person_x = w * 0.62
        person_h = h * 0.50
        person_foot = h * 0.95
        nose = _person_keypoints(person_x, person_foot, person_h)[0]
        rest_wrist = (person_x + person_h * 0.10, person_foot - person_h * 0.49)

        cycle = t % 26.0
        grabbing = 9.0 <= cycle < 12.0
        drinking = 12.0 <= cycle < 15.0
        mouth = (nose[0] + person_h * 0.02, nose[1] + person_h * 0.055)

        wrist = rest_wrist
        if grabbing:
            wrist = (float(box_center[0]), float(box_center[1]))
        elif drinking:
            wrist = mouth

        cup_w, cup_h = int(w * 0.035), int(h * 0.065)
        if drinking:
            cup_center = (int(wrist[0]), int(wrist[1] + cup_h * 0.3))
        else:
            cup_center = (int(w * 0.52), table_y - cup_h // 2)
        cup_box = (
            cup_center[0] - cup_w // 2,
            cup_center[1] - cup_h // 2,
            cup_center[0] + cup_w // 2,
            cup_center[1] + cup_h // 2,
        )
        cv2.rectangle(frame, cup_box[:2], cup_box[2:], (200, 215, 225), -1)
        cv2.rectangle(frame, cup_box[:2], cup_box[2:], (150, 165, 180), 2)
        cv2.ellipse(frame, cup_center, (cup_w // 2, max(3, cup_h // 8)), 0, 0, 360, (170, 185, 200), -1)

        kp = _person_keypoints(
            person_x,
            person_foot,
            person_h,
            wrist_right=wrist,
        )
        _draw_person(frame, kp, SHIRT_ELDER)

        detections = [
            _detection_from_kp(kp, "elderly"),
            Detection(box=tuple(float(v) for v in medicine_box), score=0.9, label="medicine_box"),
            Detection(box=tuple(float(v) for v in cup_box), score=0.87, label="cup"),
        ]
        return frame, detections


DEMO_KIND_BY_PIPELINE = {
    "child_danger": "child",
    "rain_clothes": "rain",
    "medicine": "medicine",
}
