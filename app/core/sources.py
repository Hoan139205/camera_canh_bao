"""Nguồn video: mô phỏng, file .mp4, RTSP/HTTP, USB webcam."""

from __future__ import annotations

import os
import time

import cv2
import numpy as np

from ..config import CameraConfig
from .simulator import DEMO_KIND_BY_PIPELINE, SceneSimulator
from .types import Detection


class VideoSource:
    description = "nguồn"

    def open(self) -> None:
        pass

    def read(self) -> tuple[bool, np.ndarray | None, list[Detection] | None]:
        """Trả về (ok, frame BGR, ground-truth detection hoặc None)."""
        raise NotImplementedError

    def release(self) -> None:
        pass


class DemoSource(VideoSource):
    """Sinh cảnh + detection tổng hợp, không cần camera/model."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.simulator = SceneSimulator(kind)
        self._t0 = 0.0
        self.description = f"Mô phỏng ({kind})"

    def open(self) -> None:
        self._t0 = time.monotonic()

    def read(self) -> tuple[bool, np.ndarray | None, list[Detection] | None]:
        t = time.monotonic() - self._t0
        frame, detections = self.simulator.step(t)
        return True, frame, detections


class OpenCVSource(VideoSource):
    def __init__(self, spec: dict) -> None:
        self.spec = spec
        self.kind = str(spec.get("type", "usb"))
        self.value = str(spec.get("value", "")).strip()
        self.cap: cv2.VideoCapture | None = None
        self._is_file = self.kind == "file"
        self._last_attempt = 0.0
        self.description = self._describe()

    def _describe(self) -> str:
        if self.kind == "file":
            return f"Video test: {self.value or '(chưa chọn file)'}"
        if self.kind == "rtsp":
            return f"RTSP: {self.value or '(chưa nhập URL)'}"
        return f"USB Webcam: {self.value or '0'}"

    # ------------------------------------------------------------------
    def open(self) -> None:
        if self._is_file:
            if not self.value:
                raise RuntimeError("Chưa chọn file video test")
            cap = cv2.VideoCapture(self.value)
        elif self.kind == "rtsp":
            if not self.value:
                raise RuntimeError("Chưa nhập URL RTSP/HTTP")
            cap = cv2.VideoCapture(self.value)
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
        else:
            index = int(self.value) if self.value.isdigit() else 0
            cap = None
            if os.name == "nt":
                cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
                if not cap.isOpened():
                    cap.release()
                    cap = None
            if cap is None:
                cap = cv2.VideoCapture(index)

        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            raise RuntimeError(f"Không mở được nguồn: {self.description}")
        self.cap = cap

    def read(self) -> tuple[bool, np.ndarray | None, list[Detection] | None]:
        if self.cap is None:
            if time.monotonic() - self._last_attempt < 2.0:
                return False, None, None
            try:
                self.open()
            except Exception:
                self._last_attempt = time.monotonic()
                return False, None, None
            self._last_attempt = time.monotonic()

        ok, frame = self.cap.read()
        if ok and frame is not None:
            return True, frame, None

        if self._is_file:
            try:
                self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = self.cap.read()
                if ok and frame is not None:
                    return True, frame, None
            except Exception:
                pass
            return False, None, None

        # RTSP/USB mất kết nối -> thử mở lại (giới hạn 2 giây/lần)
        self._last_attempt = 0.0
        try:
            self.release()
            self.open()
        except Exception:
            self._last_attempt = time.monotonic()
        return False, None, None

    def release(self) -> None:
        if self.cap is not None:
            try:
                self.cap.release()
            finally:
                self.cap = None


def build_source(camera: CameraConfig) -> VideoSource:
    spec = camera.source
    source_type = str(spec.get("type", "demo")).lower()
    if source_type == "demo" or source_type == "simulation":
        kind = str(spec.get("value") or "").strip() or DEMO_KIND_BY_PIPELINE.get(
            camera.pipeline, "child"
        )
        return DemoSource(kind)
    return OpenCVSource(spec)
