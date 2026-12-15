"""ByteTrack-lite: gán ID đối tượng ổn định giữa các khung hình.

Cài đặt hai tầng association giống ByteTrack (high-score trước, low-score sau)
bằng IoU + vận tốc dự đoán, không phụ thuộc thư viện ngoài.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np

from ..core.geometry import iou
from .types import Detection, Track

PERSON_LABELS = {"child", "adult", "elderly"}


def _compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    return a in PERSON_LABELS and b in PERSON_LABELS


class ByteTrackerLite:
    def __init__(
        self,
        high_threshold: float = 0.5,
        low_threshold: float = 0.1,
        match_iou: float = 0.25,
        max_lost: int = 30,
    ) -> None:
        self.high_threshold = high_threshold
        self.low_threshold = low_threshold
        self.match_iou = match_iou
        self.max_lost = max_lost
        self._tracks: list[Track] = []
        self._lost: dict[int, int] = {}
        self._next_id = 1

    # ------------------------------------------------------------------
    def update(self, detections: Iterable[Detection], dt: float = 1.0) -> list[Track]:
        detections = list(detections)
        self._predict(dt)

        high = [d for d in detections if d.score >= self.high_threshold]
        low = [
            d
            for d in detections
            if self.low_threshold <= d.score < self.high_threshold
        ]

        matched_tracks: set[int] = set()
        matched_dets: set[int] = set()

        # Tầng 1: detection độ tin cậy cao
        for ti, di in self._match(list(range(len(self._tracks))), high).items():
            self._apply(self._tracks[ti], high[di])
            matched_tracks.add(ti)
            matched_dets.add(di)

        # Tầng 2: detection độ tin cậy thấp, cứu các track đang bị che khuất
        remaining = [i for i in range(len(self._tracks)) if i not in matched_tracks]
        for ti, di in self._match(remaining, low).items():
            self._apply(self._tracks[ti], low[di])
            matched_tracks.add(ti)
            self._lost[self._tracks[ti].track_id] = 0

        # Track không được khớp -> tăng bộ đếm mất dấu
        for ti, track in enumerate(self._tracks):
            if ti not in matched_tracks:
                self._lost[track.track_id] = self._lost.get(track.track_id, 0) + 1

        # Detection mới -> tạo track mới
        for di, det in enumerate(high):
            if di in matched_dets:
                continue
            track = Track(
                track_id=self._next_id,
                label=det.label,
                box=det.box,
                score=det.score,
                keypoints=None if det.keypoints is None else det.keypoints.copy(),
                kp_conf=None if det.kp_conf is None else det.kp_conf.copy(),
            )
            self._next_id += 1
            self._tracks.append(track)
            self._lost[track.track_id] = 0

        # Dọn track mất dấu quá lâu
        alive: list[Track] = []
        for track in self._tracks:
            lost = self._lost.get(track.track_id, 0)
            track.age += 1
            if lost <= self.max_lost:
                alive.append(track)
        self._tracks = alive
        self._lost = {tid: lost for tid, lost in self._lost.items() if lost <= self.max_lost}

        return [t for t in self._tracks if self._lost.get(t.track_id, 0) == 0]

    # ------------------------------------------------------------------
    def reset(self) -> None:
        self._tracks.clear()
        self._lost.clear()
        self._next_id = 1

    def _predict(self, dt: float) -> None:
        for track in self._tracks:
            vx, vy = track.velocity
            if vx == 0.0 and vy == 0.0:
                continue
            track.box = (
                track.box[0] + vx * dt,
                track.box[1] + vy * dt,
                track.box[2] + vx * dt,
                track.box[3] + vy * dt,
            )
            if track.keypoints is not None:
                track.keypoints = track.keypoints + np.array([vx * dt, vy * dt])

    def _match(self, track_indices: list[int], detections: list[Detection]) -> dict[int, int]:
        if not track_indices or not detections:
            return {}
        candidates: list[tuple[float, int, int]] = []
        for ti in track_indices:
            track = self._tracks[ti]
            for di, det in enumerate(detections):
                if not _compatible(track.label, det.label):
                    continue
                score = iou(track.box, det.box)
                if score >= self.match_iou:
                    candidates.append((score, ti, di))
        candidates.sort(key=lambda item: item[0], reverse=True)

        used_tracks: set[int] = set()
        used_dets: set[int] = set()
        result: dict[int, int] = {}
        for _, ti, di in candidates:
            if ti in used_tracks or di in used_dets:
                continue
            used_tracks.add(ti)
            used_dets.add(di)
            result[ti] = di
        return result

    def _apply(self, track: Track, det: Detection) -> None:
        old_cx, old_cy = track.center
        new_cx, new_cy = det.center
        vx = (new_cx - old_cx) * 0.6 + track.velocity[0] * 0.4
        vy = (new_cy - old_cy) * 0.6 + track.velocity[1] * 0.4
        track.velocity = (vx, vy)
        track.box = det.box
        track.label = det.label
        track.score = det.score
        track.keypoints = None if det.keypoints is None else det.keypoints.copy()
        track.kp_conf = None if det.kp_conf is None else det.kp_conf.copy()
        self._lost[track.track_id] = 0
