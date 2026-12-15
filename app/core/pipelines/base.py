"""Khung chung cho 3 luồng xử lý dữ liệu."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np

from ...config import PIPELINE_TITLES, CameraConfig
from ..geometry import ZoneShape, to_pixels
from ..types import Alert, Highlight, Track

LEVELS = {"ok": 0, "watch": 1, "warning": 2, "critical": 3}


def severity(level: str) -> int:
    return LEVELS.get(level, 0)


@dataclass
class PipelineResult:
    status_text: str = ""
    level: str = "ok"
    alerts: list[Alert] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)
    highlights: list[Highlight] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


class BasePipeline:
    kind = "base"
    zone_key = ""

    def __init__(self, camera: CameraConfig) -> None:
        self.camera = camera
        self.title = PIPELINE_TITLES.get(camera.pipeline, camera.pipeline)

    # ------------------------------------------------------------------
    def param(self, key: str, default: Any = None) -> Any:
        return self.camera.param(key, default)

    def zone_shape(self, width: int, height: int) -> ZoneShape:
        return ZoneShape(to_pixels(self.camera.zone(self.zone_key), width, height))

    def reset(self) -> None:
        """Xoá trạng thái nội bộ khi khởi động lại camera."""

    def process(
        self,
        frame: np.ndarray,
        tracks: list[Track],
        ctx: dict[str, Any],
    ) -> PipelineResult:
        raise NotImplementedError

    # ------------------------------------------------------------------
    def make_alert(
        self, level: str, title: str, message: str, **extra: Any
    ) -> Alert:
        return Alert(
            camera_id=self.camera.id,
            camera_name=self.camera.name,
            pipeline=self.camera.pipeline,
            level=level,
            title=title,
            message=message,
            extra=extra,
        )


def context(
    now: datetime,
    now_ts: float,
    m_per_px: float,
    sensors: dict[str, dict[str, Any]] | None = None,
    fps: float = 0.0,
) -> dict[str, Any]:
    return {
        "now": now,
        "now_ts": now_ts,
        "m_per_px": m_per_px,
        "sensors": sensors or {},
        "fps": fps,
    }
