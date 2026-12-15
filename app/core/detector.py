"""Bộ nhận diện YOLO: detect vật thể + pose 17 điểm khớp.

- Model được nạp lazy, dùng chung giữa các camera worker (tiết kiệm VRAM/RAM).
- Inference được khoá bằng mutex vì một instance YOLO không thread-safe.
- Nếu thiếu ``ultralytics`` hoặc thiếu file weights, ``YoloEngine.ready`` = False
  và ứng dụng chuyển sang chế độ mô phỏng (không có nhận diện thật).
"""

from __future__ import annotations

import threading
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np

from ..config import APP_ROOT
from .types import Detection

PERSON_FAMILY = {"person", "child", "adult", "elderly"}

# Tên lớp model -> vai trò trong ứng dụng
CLASS_ALIASES: dict[str, str] = {
    "person": "person",
    "people": "person",
    "child": "child",
    "kid": "child",
    "adult": "adult",
    "elderly": "elderly",
    "old_person": "elderly",
    "cup": "cup",
    "glass": "cup",
    "mug": "cup",
    "bottle": "cup",
    "medicine_box": "medicine_box",
    "medicinebox": "medicine_box",
    "medicine": "medicine_box",
    "pill_box": "medicine_box",
    "pillbox": "medicine_box",
    "drug_box": "medicine_box",
    "clothes_hanging": "clothes_hanging",
    "clothes": "clothes_hanging",
    "hanging_clothes": "clothes_hanging",
    "shirt": "clothes_hanging",
    "towel": "clothes_hanging",
    "hanger": "clothes_hanging",
}


def normalize_label(raw: str) -> str:
    name = unicodedata.normalize("NFKD", str(raw)).strip().lower()
    name = name.replace(" ", "_").replace("-", "_")
    return "".join(ch for ch in name if ch.isalnum() or ch == "_")


def role_for(raw: str) -> str:
    key = normalize_label(raw)
    return CLASS_ALIASES.get(key, key)


def _resolve(path_value: str) -> Path:
    path = Path(str(path_value))
    return path if path.is_absolute() else (APP_ROOT / path)


def classify_persons(detections: list[Detection], frame_height: int) -> None:
    """Phân biệt người lớn / trẻ nhỏ theo chiều cao bbox.

    Khi có >= 2 người trong khung: so tương đối với người cao nhất.
    Khi chỉ có 1 người: dùng ngưỡng theo tỷ lệ chiều cao khung hình.
    """
    persons = [d for d in detections if d.label in PERSON_FAMILY]
    if not persons:
        return
    tallest = max(d.height for d in persons)
    if len(persons) >= 2:
        for det in persons:
            ratio = det.height / tallest if tallest > 0 else 1.0
            det.label = "child" if ratio < 0.72 else "adult"
    else:
        for det in persons:
            det.label = "child" if det.height < 0.36 * frame_height else "adult"


class YoloEngine:
    """Bọc Ultralytics YOLO cho cả detect và pose."""

    def __init__(self, pose_path: str, detect_path: str) -> None:
        self.pose_path = str(pose_path)
        self.detect_path = str(detect_path)
        self.ready = False
        self.message = "Chưa nạp model"
        self._lock = threading.Lock()
        self._loaded = False
        self._pose_model: Any = None
        self._detect_model: Any = None

    # ------------------------------------------------------------------
    def load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            try:
                from ultralytics import YOLO  # noqa: WPS433
            except Exception as exc:  # pragma: no cover - tuỳ môi trường
                self.message = (
                    "Không nạp được ultralytics "
                    f"({exc.__class__.__name__}: {exc}). "
                    "Chạy ở chế độ mô phỏng hoặc cài requirements-ai.txt"
                )
                return

            pose_file = _resolve(self.pose_path)
            detect_file = _resolve(self.detect_path)
            missing: list[str] = []
            if pose_file.exists():
                try:
                    self._pose_model = YOLO(str(pose_file))
                except Exception as exc:
                    missing.append(f"pose: {exc}")
            else:
                missing.append(f"thiếu {self.pose_path}")
            if detect_file.exists():
                try:
                    self._detect_model = YOLO(str(detect_file))
                except Exception as exc:
                    missing.append(f"detect: {exc}")
            else:
                missing.append(f"thiếu {self.detect_path}")

            self.ready = self._pose_model is not None or self._detect_model is not None
            if self.ready:
                parts = []
                if self._pose_model is not None:
                    parts.append("pose")
                if self._detect_model is not None:
                    parts.append("detect")
                self.message = "Sẵn sàng: " + " + ".join(parts)
                if missing:
                    self.message += " (" + ", ".join(missing) + ")"
            else:
                self.message = "Không nạp được model: " + ", ".join(missing)

    # ------------------------------------------------------------------
    @property
    def is_loading(self) -> bool:
        return not self._loaded

    def detect(
        self, frame: np.ndarray, conf: float = 0.35, imgsz: int = 640
    ) -> list[Detection]:
        if not self.ready:
            return []
        height, width = frame.shape[:2]
        detections: list[Detection] = []
        with self._lock:
            if self._pose_model is not None:
                detections.extend(self._run_pose(frame, conf, imgsz))
            if self._detect_model is not None:
                detections.extend(self._run_detect(frame, conf, imgsz))

        result: list[Detection] = []
        for det in detections:
            box = (
                max(0.0, det.box[0]),
                max(0.0, det.box[1]),
                min(float(width - 1), det.box[2]),
                min(float(height - 1), det.box[3]),
            )
            if box[2] - box[0] < 4 or box[3] - box[1] < 4:
                continue
            det.box = box
            result.append(det)

        classify_persons(result, height)
        return result

    # ------------------------------------------------------------------
    def _run_pose(self, frame: np.ndarray, conf: float, imgsz: int) -> list[Detection]:
        outputs = self._pose_model.predict(
            frame, conf=conf, imgsz=imgsz, verbose=False
        )
        detections: list[Detection] = []
        for result in outputs:
            boxes = getattr(result, "boxes", None)
            if boxes is None or len(boxes) == 0:
                continue
            xyxy = boxes.xyxy.cpu().numpy()
            scores = boxes.conf.cpu().numpy()
            keypoints = getattr(result, "keypoints", None)
            kp_xy = keypoints.xy.cpu().numpy() if keypoints is not None else None
            kp_conf = (
                keypoints.conf.cpu().numpy()
                if keypoints is not None and getattr(keypoints, "conf", None) is not None
                else None
            )
            for index in range(len(xyxy)):
                box = tuple(float(v) for v in xyxy[index][:4])
                kp = None
                conf_arr = None
                if kp_xy is not None and index < len(kp_xy):
                    kp = np.asarray(kp_xy[index], dtype=float)
                    conf_arr = (
                        np.asarray(kp_conf[index], dtype=float)
                        if kp_conf is not None and index < len(kp_conf)
                        else np.ones(len(kp), dtype=float)
                    )
                detections.append(
                    Detection(
                        box=box,
                        score=float(scores[index]),
                        label="person",
                        keypoints=kp,
                        kp_conf=conf_arr,
                    )
                )
        return detections

    def _run_detect(self, frame: np.ndarray, conf: float, imgsz: int) -> list[Detection]:
        outputs = self._detect_model.predict(
            frame, conf=conf, imgsz=imgsz, verbose=False
        )
        names = getattr(self._detect_model, "names", {}) or {}
        detections: list[Detection] = []
        for result in outputs:
            boxes = getattr(result, "boxes", None)
            if boxes is None or len(boxes) == 0:
                continue
            xyxy = boxes.xyxy.cpu().numpy()
            scores = boxes.conf.cpu().numpy()
            classes = boxes.cls.cpu().numpy().astype(int)
            for index in range(len(xyxy)):
                raw_name = names.get(int(classes[index]), str(classes[index]))
                label = role_for(raw_name)
                if label in PERSON_FAMILY and self._pose_model is not None:
                    continue  # đã có từ model pose
                detections.append(
                    Detection(
                        box=tuple(float(v) for v in xyxy[index][:4]),
                        score=float(scores[index]),
                        label=label,
                    )
                )
        return detections


class ModelRegistry:
    """Chia sẻ model giữa nhiều camera worker."""

    _lock = threading.Lock()
    _engines: dict[tuple[str, str], YoloEngine] = {}

    @classmethod
    def engine(cls, pose_path: str, detect_path: str) -> YoloEngine:
        key = (str(pose_path), str(detect_path))
        with cls._lock:
            engine = cls._engines.get(key)
            if engine is None:
                engine = YoloEngine(key[0], key[1])
                cls._engines[key] = engine
            return engine
