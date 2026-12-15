"""Luồng 3: nhắc nhở uống thuốc đúng giờ cho người cao tuổi."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

import numpy as np

from ..geometry import pixel_distance, point_in_box
from ..types import Track
from .base import BasePipeline, PipelineResult


def parse_hhmm(text: Any, fallback: time) -> time:
    try:
        hour, minute = str(text).split(":")[:2]
        return time(int(hour), int(minute))
    except (ValueError, TypeError):
        return fallback


def _slot_bounds(slot: dict) -> tuple[time, time]:
    return (
        parse_hhmm(slot.get("start"), time(7, 0)),
        parse_hhmm(slot.get("end"), time(8, 0)),
    )


class MedicinePipeline(BasePipeline):
    kind = "medicine"
    zone_key = "medicine_zone"

    def __init__(self, camera) -> None:
        super().__init__(camera)
        self._taken: dict[str, set[str]] = {}
        self._reminded: dict[str, set[str]] = {}
        self._hand_on_box_ts: float | None = None
        self._last_confirm_ts = -1e9

    def reset(self) -> None:
        self._hand_on_box_ts = None

    # ------------------------------------------------------------------
    def process(
        self, frame: np.ndarray, tracks: list[Track], ctx: dict
    ) -> PipelineResult:
        height, width = frame.shape[:2]
        now: datetime = ctx["now"]
        now_ts = float(ctx["now_ts"])
        window_s = float(self.param("behavior_window_s", 3.0))
        grace_min = float(self.param("grace_min", 15))
        result = PipelineResult()

        zone = self.zone_shape(width, height)
        if not zone.valid:
            result.status_text = "Chưa vẽ vùng bàn thuốc – bật “Vẽ vùng ROI” để khoanh vùng"
            result.level = "warning"
            return result

        today = now.date().isoformat()
        taken_today = self._taken.setdefault(today, set())
        reminded_today = self._reminded.setdefault(today, set())
        self._prune(today)

        # --- xác định khung giờ hiện tại / quá giờ / kế tiếp
        slots = list(self.param("slots", []) or [])
        active_slot: dict | None = None
        active_end: datetime | None = None
        next_slot: dict | None = None
        overdue: list[tuple[dict, datetime]] = []
        for slot in slots:
            start, end = _slot_bounds(slot)
            name = str(slot.get("name", ""))
            end_dt = datetime.combine(now.date(), end)
            if now.time() < start:
                if next_slot is None:
                    next_slot = slot
                continue
            if now.time() <= end:
                active_slot = slot
                active_end = end_dt
                continue
            if name not in taken_today:
                overdue.append((slot, end_dt))

        # --- nhận diện hành vi: tay chạm hộp thuốc rồi đưa lên miệng cùng cốc nước
        persons = [t for t in tracks if t.label in ("elderly", "adult")]
        box = next(
            (t for t in tracks if t.label == "medicine_box" and zone.contains(t.center)),
            None,
        )
        cup = next(
            (
                t
                for t in tracks
                if t.label == "cup"
                and (
                    zone.contains(t.center)
                    or (
                        box is not None
                        and pixel_distance(t.center, box.center) < box.width * 1.8
                    )
                )
            ),
            None,
        )

        confirmed = False
        if box is not None:
            for person in persons:
                nose = person.nose
                for wrist in person.wrists():
                    if point_in_box(wrist, box.box, margin_px=box.width * 0.25):
                        self._hand_on_box_ts = now_ts
                    if nose is None or self._hand_on_box_ts is None:
                        continue
                    if now_ts - self._hand_on_box_ts > window_s:
                        continue
                    mouth = (nose[0], nose[1] + person.height * 0.05)
                    if pixel_distance(wrist, mouth) <= max(14.0, person.height * 0.11):
                        confirmed = True

        if confirmed and cup is None:
            confirmed = False  # phải có cốc nước trong vùng bàn thuốc

        if confirmed and now_ts - self._last_confirm_ts > 5.0:
            self._last_confirm_ts = now_ts
            self._hand_on_box_ts = None
            if active_slot is not None:
                name = str(active_slot["name"])
                if name not in taken_today:
                    taken_today.add(name)
                    result.alerts.append(
                        self.make_alert(
                            "info",
                            f"Đã uống thuốc ({name})",
                            f"{self.camera.name}: ghi nhận hành vi uống thuốc lúc "
                            f"{now.strftime('%H:%M')}.",
                            slot=name,
                        )
                    )
                    if self.param("notify_enabled", True):
                        result.actions.append({"type": "notify"})
            else:
                result.alerts.append(
                    self.make_alert(
                        "info",
                        "Đã uống thuốc (ngoài khung giờ)",
                        f"Phát hiện hành vi uống thuốc ngoài khung giờ quy định lúc "
                        f"{now.strftime('%H:%M')}.",
                    )
                )
                if self.param("notify_enabled", True):
                    result.actions.append({"type": "notify"})

        # --- nhắc nhở nếu đã quá giờ mà chưa uống
        for slot, end_dt in overdue:
            name = str(slot.get("name", ""))
            if now <= end_dt + timedelta(minutes=grace_min):
                continue
            if name in reminded_today:
                continue
            reminded_today.add(name)
            result.alerts.append(
                self.make_alert(
                    "critical",
                    f"Chưa uống thuốc ({name})",
                    f"Hết khung giờ {slot.get('start')}–{slot.get('end')} mà chưa ghi nhận "
                    f"uống thuốc ({name}). Hãy gọi điện nhắc người thân uống thuốc.",
                    slot=name,
                )
            )
            result.actions.append({"type": "notify"})

        # --- trạng thái hiển thị trên UI
        if active_slot is not None and active_end is not None:
            name = str(active_slot["name"])
            if name in taken_today:
                result.status_text = f"Đã uống thuốc ({name}) – {now.strftime('%H:%M')}"
                result.level = "ok"
            else:
                over_time = now > active_end + timedelta(minutes=grace_min)
                remaining = (active_end - now).total_seconds() / 60.0
                if over_time:
                    result.status_text = (
                        f"CHƯA uống thuốc ({name}) – đã quá {grace_min:.0f} phút"
                    )
                    result.level = "critical"
                else:
                    result.status_text = (
                        f"Chưa uống thuốc ({name}) – còn {max(0, remaining):.0f} phút"
                    )
                    result.level = "watch"
        elif overdue:
            name = str(overdue[0][0].get("name", ""))
            result.status_text = f"CHƯA uống thuốc ({name}) – đã quá khung giờ"
            result.level = "critical"
        elif next_slot is not None:
            result.status_text = (
                f"Ngoài khung giờ uống thuốc – lịch kế tiếp: {next_slot['name']} "
                f"({next_slot.get('start')})"
            )
            result.level = "ok"
        elif slots:
            result.status_text = "Đã hết khung giờ uống thuốc hôm nay"
            result.level = "ok"
        else:
            result.status_text = "Chưa cấu hình lịch uống thuốc"
            result.level = "warning"

        result.metrics = {
            "person": len(persons) > 0,
            "medicine_box": box is not None,
            "cup": cup is not None,
            "hand_on_box": self._hand_on_box_ts is not None,
            "taken": sorted(taken_today),
        }
        return result

    # ------------------------------------------------------------------
    def _prune(self, today: str) -> None:
        for store in (self._taken, self._reminded):
            for key in list(store.keys()):
                if key != today:
                    del store[key]
