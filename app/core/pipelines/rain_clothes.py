"""Luồng 2: tự động thu quần áo / đóng cửa sổ khi trời mưa."""

from __future__ import annotations

import cv2
import numpy as np

from ..types import Highlight, Track
from .base import BasePipeline, PipelineResult


class RainClothesPipeline(BasePipeline):
    kind = "rain_clothes"
    zone_key = "drying_zone"

    def __init__(self, camera) -> None:
        super().__init__(camera)
        self._retracted = False
        self._rain_since: float | None = None
        self._last_alert_ts = -1e9
        self._last_action_ts = -1e9

    def reset(self) -> None:
        self._retracted = False
        self._rain_since = None
        self._last_alert_ts = -1e9

    # ------------------------------------------------------------------
    def process(
        self, frame: np.ndarray, tracks: list[Track], ctx: dict
    ) -> PipelineResult:
        height, width = frame.shape[:2]
        now_ts = float(ctx["now_ts"])
        cooldown_s = float(self.param("cooldown_s", 60.0))
        sensor_timeout = float(self.param("sensor_timeout_s", 30.0))
        threshold = float(self.param("brightness_threshold", 80.0))
        min_clothes = max(1, int(self.param("min_clothes", 1)))
        auto_action = bool(self.param("auto_action", True))

        result = PipelineResult()
        zone = self.zone_shape(width, height)
        if not zone.valid:
            result.status_text = "Chưa vẽ vùng giàn phơi – bật “Vẽ vùng ROI” để khoanh vùng"
            result.level = "warning"
            return result

        clothes = [
            t
            for t in tracks
            if t.label == "clothes_hanging" and zone.contains(t.center)
        ]

        # --- tín hiệu mưa: cảm biến ESP32 (MQTT) hoặc phân tích ảnh
        band = frame[: max(1, int(height * 0.45)), :, :]
        gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
        brightness = float(gray.mean())
        contrast = float(gray.std())

        sensors = ctx.get("sensors") or {}
        sensor = sensors.get("rain")
        sensor_fresh = bool(sensor) and float(sensor.get("age_s", 1e9)) <= sensor_timeout
        sensor_rain = bool(sensor.get("value")) if sensor_fresh else False
        vision_rain = brightness < threshold
        rain = sensor_rain or vision_rain
        rain_source = []
        if sensor_rain:
            rain_source.append("cảm biến mưa")
        if vision_rain:
            rain_source.append(f"ảnh (độ sáng {brightness:.0f})")
        if not rain and sensor_fresh and sensor and sensor.get("value") is not None:
            rain_source.append("cảm biến báo khô")

        if rain:
            if self._rain_since is None:
                self._rain_since = now_ts
        else:
            self._rain_since = None
            if self._retracted:
                self._retracted = False

        enough = len(clothes) >= min_clothes
        decision = rain and enough

        if decision and auto_action:
            if not self._retracted and now_ts - self._last_action_ts >= cooldown_s:
                self._retracted = True
                self._last_action_ts = now_ts
                device = self.param("retract_device", "balcony_dryer")
                result.actions.append(
                    {
                        "type": "mqtt",
                        "device": device,
                        "payload": {
                            "action": "retract",
                            "position": "in",
                            "close_window": True,
                            "reason": "rain_detected",
                        },
                    }
                )
                message = (
                    f"Phát hiện mưa ({', '.join(rain_source) or 'phân tích ảnh'}) và có "
                    f"{len(clothes)} bộ quần áo trên giàn. Đã gửi lệnh thu giàn phơi và đóng cửa sổ."
                )
                result.alerts.append(
                    self.make_alert(
                        "warning",
                        "Đã thu quần áo và đóng cửa sổ",
                        message,
                        clothes=len(clothes),
                        brightness=round(brightness, 1),
                    )
                )
                if self.param("notify_enabled", True):
                    result.actions.append({"type": "notify"})
                self._last_alert_ts = now_ts
            result.status_text = (
                f"Đã thu quần áo ({len(clothes)} bộ) – đóng cửa sổ"
                if self._retracted
                else "Có mưa – đang gửi lệnh thu quần áo"
            )
            result.level = "warning"
        elif decision and not auto_action:
            if now_ts - self._last_alert_ts >= cooldown_s:
                self._last_alert_ts = now_ts
                result.alerts.append(
                    self.make_alert(
                        "warning",
                        "Có mưa nhưng chưa bật tự động thu quần áo",
                        f"Trời mưa và còn {len(clothes)} bộ quần áo trên giàn. "
                        "Bật “Tự động thu quần áo” hoặc thu tay.",
                        clothes=len(clothes),
                    )
                )
                if self.param("notify_enabled", True):
                    result.actions.append({"type": "notify"})
            result.status_text = f"Có mưa – {len(clothes)} bộ quần áo chưa được thu"
            result.level = "critical"
        elif enough:
            result.status_text = f"Có {len(clothes)} bộ quần áo – trời khô, giàn đang mở"
            result.level = "ok"
        else:
            result.status_text = "Không có quần áo trên giàn"
            result.level = "ok"

        if self._retracted:
            result.highlights.append(
                Highlight(
                    kind="label",
                    points=[(width * 0.5, height * 0.56)],
                    text="GIÀN PHƠI ĐÃ THU VÀO",
                    color="#FFD166",
                )
            )

        result.metrics = {
            "clothes": len(clothes),
            "brightness": round(brightness, 1),
            "contrast": round(contrast, 1),
            "rain": rain,
            "rain_source": ", ".join(rain_source),
            "retracted": self._retracted,
        }
        return result
