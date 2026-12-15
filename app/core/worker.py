"""Worker thread cho mỗi camera: đọc khung hình -> detect/pose -> track -> pipeline."""

from __future__ import annotations

import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal

from ..config import AppConfig, CameraConfig
from ..iot import HardwareBridge, NotifierService
from .detector import ModelRegistry, YoloEngine
from .geometry import meters_per_pixel
from .pipelines import BasePipeline, build_pipeline
from .sources import DemoSource, OpenCVSource, VideoSource, build_source
from .tracker import ByteTrackerLite
from .types import Alert, Highlight, Track


@dataclass
class FramePacket:
    """Gói dữ liệu gửi từ worker sang UI."""

    camera_id: str
    image: np.ndarray | None  # RGB
    tracks: list[Track]
    status_text: str
    level: str
    highlights: list[Highlight]
    fps: float
    ts: float
    source_label: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)


class CameraWorker(QThread):
    frame_ready = Signal(object)
    alert_ready = Signal(object)
    log = Signal(str, str, str)  # camera_id, level, message

    def __init__(
        self,
        camera: CameraConfig,
        config: AppConfig,
        bridge: HardwareBridge,
        notifier: NotifierService,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.camera = camera
        self.config = config
        self._bridge = bridge
        self._notifier = notifier
        self._stop = False
        self._source: VideoSource | None = None
        self._pipeline: BasePipeline = build_pipeline(camera)
        self._tracker = ByteTrackerLite()
        models = config.models
        self._engine: YoloEngine = ModelRegistry.engine(
            str(models.get("pose", "")), str(models.get("detect", ""))
        )
        self._fps = 0.0
        self._fail_count = 0

    # ------------------------------------------------------------------
    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            self._run()
        except Exception:
            self.log.emit(
                self.camera.id,
                "error",
                "Worker dừng do lỗi:\n" + traceback.format_exc(),
            )
        finally:
            if self._source is not None:
                self._source.release()
                self._source = None

    def stop(self, timeout_ms: int = 3000) -> None:
        self._stop = True
        self.wait(timeout_ms)

    @property
    def model_status(self) -> str:
        return self._engine.message

    # ------------------------------------------------------------------
    def _run(self) -> None:
        source = build_source(self.camera)
        self._source = source
        self._pipeline.reset()

        if isinstance(source, DemoSource):
            self.log.emit(
                self.camera.id,
                "info",
                "Chế độ mô phỏng: detection tổng hợp, không cần model YOLO",
            )
        else:
            self._engine.load()
            if not self._engine.ready:
                self.log.emit(
                    self.camera.id,
                    "warning",
                    f"Chưa có model YOLO – {self._engine.message}",
                )
            else:
                self.log.emit(self.camera.id, "info", f"Model: {self._engine.message}")

        if not self._open_source(source):
            return
        self.log.emit(self.camera.id, "info", f"Nguồn: {source.description}")

        target_fps = float(self.camera.source.get("fps") or self.config.fps_limit)
        frame_dt = 1.0 / max(1.0, target_fps)
        last_tick = time.time()

        while not self._stop:
            tick = time.time()
            ok, frame, truth = self._read_frame(source)
            if not ok or frame is None:
                time.sleep(0.03)
                continue

            try:
                packet = self._process(frame, truth)
            except Exception:
                self.log.emit(
                    self.camera.id,
                    "error",
                    "Lỗi xử lý khung hình:\n" + traceback.format_exc(),
                )
                continue

            now = time.time()
            delta = max(1e-3, now - last_tick)
            last_tick = now
            self._fps = self._fps * 0.8 + (1.0 / delta) * 0.2 if self._fps else 1.0 / delta
            packet.fps = self._fps
            packet.ts = now
            self.frame_ready.emit(packet)

            remaining = frame_dt - (time.time() - tick)
            if remaining > 0:
                time.sleep(remaining)

    # ------------------------------------------------------------------
    def _open_source(self, source: VideoSource) -> bool:
        attempt = 0
        while not self._stop:
            try:
                source.open()
                return True
            except Exception as exc:
                attempt += 1
                self.log.emit(
                    self.camera.id,
                    "error",
                    f"Không mở được nguồn ({source.description}): {exc}",
                )
                if attempt >= 3:
                    return False
                time.sleep(1.5)
        return False

    def _read_frame(
        self, source: VideoSource
    ) -> tuple[bool, np.ndarray | None, list | None]:
        try:
            ok, frame, truth = source.read()
        except Exception:
            ok, frame, truth = False, None, None
        if not ok or frame is None:
            self._fail_count += 1
            if self._fail_count in (1, 60):
                self.log.emit(
                    self.camera.id, "warning", "Chưa đọc được khung hình – đang thử lại…"
                )
            return False, None, None
        self._fail_count = 0
        return True, frame, truth

    # ------------------------------------------------------------------
    def _process(self, frame: np.ndarray, truth: list | None) -> FramePacket:
        if truth is not None:
            detections = truth
        else:
            detections = self._engine.detect(frame)
        tracks = self._tracker.update(detections)

        m_per_px = self._estimate_mpp(tracks)
        ctx: dict[str, Any] = {
            "now": datetime.now(),
            "now_ts": time.monotonic(),
            "m_per_px": m_per_px,
            "sensors": self._bridge.sensor_snapshot(),
            "fps": self._fps,
        }
        result = self._pipeline.process(frame, tracks, ctx)

        self._dispatch(result, frame)

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        return FramePacket(
            camera_id=self.camera.id,
            image=rgb,
            tracks=tracks,
            status_text=result.status_text,
            level=result.level,
            highlights=result.highlights,
            fps=self._fps,
            ts=time.time(),
            source_label=self._source.description if self._source else "",
            metrics=result.metrics,
        )

    def _estimate_mpp(self, tracks: list[Track]) -> float:
        adults = [
            t for t in tracks if t.label in ("adult", "elderly") and t.height > 2
        ]
        if adults:
            reference = max(adults, key=lambda t: t.height)
            return meters_per_pixel(
                reference.height, float(self.camera.param("adult_height_m", 1.70))
            )
        return float(self.camera.param("fallback_m_per_px", 0.0045))

    # ------------------------------------------------------------------
    def _dispatch(self, result, frame: np.ndarray) -> None:
        should_notify = any(a.get("type") == "notify" for a in result.actions)
        for action in result.actions:
            if action.get("type") != "mqtt":
                continue
            device = str(action.get("device", "device"))
            payload = action.get("payload", {})
            self._bridge.send_command(device, payload)
            self.log.emit(
                self.camera.id,
                "action",
                f"MQTT → {device}: {payload}",
            )

        for alert in result.alerts:
            alert.snapshot = self._save_snapshot(frame)
            self.alert_ready.emit(alert)
            self.log.emit(
                self.camera.id,
                alert.level,
                f"{alert.title} – {alert.message}",
            )
            if should_notify:
                self._notifier.notify(alert)

    def _save_snapshot(self, frame: np.ndarray) -> str | None:
        try:
            directory = self.config.snapshot_dir()
            name = (
                f"{self.camera.id}_{time.strftime('%Y%m%d_%H%M%S')}_"
                f"{int(time.time() * 1000) % 1000:03d}.jpg"
            )
            path = directory / name
            cv2.imwrite(str(path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            return str(path)
        except Exception:
            return None
