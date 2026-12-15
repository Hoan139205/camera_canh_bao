"""Luồng 1: giám sát trẻ nhỏ tại khu vực nguy hiểm."""

from __future__ import annotations

import numpy as np

from ..geometry import distance_m, to_pixels
from ..types import Highlight, Track
from .base import BasePipeline, PipelineResult, severity


class ChildDangerPipeline(BasePipeline):
    kind = "child_danger"
    zone_key = "danger_zone"

    def __init__(self, camera) -> None:
        super().__init__(camera)
        self._danger_since: dict[int, float] = {}
        self._alerted_at: dict[int, float] = {}

    def reset(self) -> None:
        self._danger_since.clear()
        self._alerted_at.clear()

    # ------------------------------------------------------------------
    def process(
        self, frame: np.ndarray, tracks: list[Track], ctx: dict
    ) -> PipelineResult:
        height, width = frame.shape[:2]
        now_ts = float(ctx["now_ts"])
        m_per_px = float(ctx.get("m_per_px") or self.param("fallback_m_per_px", 0.0045))
        radius_m = float(self.param("safe_radius_m", 1.5))
        delay_s = float(self.param("alert_delay_s", 2.0))
        cooldown_s = float(self.param("cooldown_s", 40.0))
        margin_px = 0.5 / max(m_per_px, 1e-6)  # cho phép "cách biên < 0.5 m"

        result = PipelineResult()
        zone = self.zone_shape(width, height)
        if not zone.valid:
            result.status_text = "Chưa vẽ vùng nguy hiểm – bật “Vẽ vùng ROI” để khoanh vùng"
            result.level = "warning"
            return result

        children = [t for t in tracks if t.label == "child"]
        adults = [t for t in tracks if t.label in ("adult", "elderly")]
        best: tuple[str, str] | None = None
        active_ids: set[int] = set()

        for child in children:
            foot = child.foot_point
            inside = zone.contains(foot) or zone.distance(foot) <= margin_px
            if not inside:
                self._danger_since.pop(child.track_id, None)
                self._alerted_at.pop(child.track_id, None)
                continue

            active_ids.add(child.track_id)
            guardian: Track | None = None
            guardian_m = float("inf")
            for adult in adults:
                dist = distance_m(child.center, adult.center, m_per_px)
                if dist < guardian_m:
                    guardian_m = dist
                    guardian = adult

            guardian_ok = guardian is not None and guardian_m <= radius_m
            if guardian is not None:
                result.highlights.append(
                    Highlight(
                        kind="line",
                        points=[child.center, guardian.center],
                        color="#63E6BE" if guardian_ok else "#FF5D5D",
                        text=f"{guardian_m:.1f} m",
                    )
                )
            result.highlights.append(
                Highlight(
                    kind="circle",
                    points=[foot],
                    radius_px=radius_m / max(m_per_px, 1e-6),
                    color="#63E6BE" if guardian_ok else "#FF5D5D",
                )
            )

            if guardian_ok:
                self._danger_since.pop(child.track_id, None)
                self._alerted_at.pop(child.track_id, None)
                candidate = (
                    "warning",
                    f"Trẻ trong vùng nguy hiểm – có người giám hộ cách {guardian_m:.1f} m",
                )
            else:
                since = self._danger_since.setdefault(child.track_id, now_ts)
                elapsed = now_ts - since
                last = self._alerted_at.get(child.track_id, -1e9)
                if elapsed >= delay_s and now_ts - last >= cooldown_s:
                    self._alerted_at[child.track_id] = now_ts
                    if guardian is None:
                        guardian_text = "không có người lớn nào trong khung hình"
                    else:
                        guardian_text = f"người lớn gần nhất cách {guardian_m:.1f} m"
                    message = (
                        f"Bé đã ở trong vùng nguy hiểm {elapsed:.1f} giây và "
                        f"{guardian_text} (bán kính an toàn {radius_m:.1f} m)."
                    )
                    result.alerts.append(
                        self.make_alert(
                            "critical",
                            "Trẻ một mình ở khu vực nguy hiểm",
                            message,
                            elapsed_s=round(elapsed, 1),
                            guardian_distance_m=None
                            if guardian is None
                            else round(guardian_m, 2),
                        )
                    )
                    if self.param("alarm_enabled", True):
                        result.actions.append(
                            {
                                "type": "mqtt",
                                "device": self.param("alarm_device", "living_room_speaker"),
                                "payload": {
                                    "action": "alarm",
                                    "duration_s": 10,
                                    "reason": "child_alone_in_danger_zone",
                                },
                            }
                        )
                    if self.param("notify_enabled", True):
                        result.actions.append({"type": "notify"})

                level = "critical" if elapsed >= delay_s else "warning"
                candidate = (
                    level,
                    f"Trẻ trong vùng nguy hiểm {elapsed:.1f}s – "
                    f"không có người lớn trong {radius_m:.1f} m",
                )

            if best is None or severity(candidate[0]) > severity(best[0]):
                best = candidate

        self._danger_since = {k: v for k, v in self._danger_since.items() if k in active_ids}
        self._alerted_at = {k: v for k, v in self._alerted_at.items() if k in active_ids}

        if not children:
            result.status_text = "Không có trẻ trong khung hình"
            result.level = "ok"
        elif best is None:
            result.status_text = f"Có {len(children)} trẻ – đang ở ngoài vùng nguy hiểm"
            result.level = "ok"
        else:
            result.status_text, result.level = best

        result.metrics = {
            "children": len(children),
            "adults": len(adults),
            "m_per_px": m_per_px,
        }
        return result
