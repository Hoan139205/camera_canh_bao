"""Chạy 3 luồng xử lý headless (không GUI) để kiểm tra và xem timeline cảnh báo.

Cách dùng:  python tools/simulate.py
Trả mã thoát 1 nếu một luồng không kích hoạt đúng như mong đợi.
"""

from __future__ import annotations

import sys
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import AppConfig  # noqa: E402
from app.core.geometry import meters_per_pixel  # noqa: E402
from app.core.pipelines import build_pipeline, context  # noqa: E402
from app.core.simulator import DEMO_KIND_BY_PIPELINE, SceneSimulator  # noqa: E402
from app.core.tracker import ByteTrackerLite  # noqa: E402
from app.core.types import Track  # noqa: E402


def run_pipeline(camera, start: datetime, seconds: float, dt: float = 0.1) -> dict:
    simulator = SceneSimulator(DEMO_KIND_BY_PIPELINE[camera.pipeline])
    tracker = ByteTrackerLite()
    pipeline = build_pipeline(camera)
    events: list[tuple[float, str, str]] = []
    commands: list[dict] = []
    result = None
    for step in range(int(seconds / dt)):
        t = step * dt
        now = start + timedelta(seconds=t)
        frame, detections = simulator.step(t)
        tracks = tracker.update(detections)
        adults = [
            tr for tr in tracks if tr.label in ("adult", "elderly") and tr.height > 2
        ]
        if adults:
            tallest = max(adults, key=lambda tr: tr.height)
            mpp = meters_per_pixel(tallest.height, 1.7)
        else:
            mpp = float(camera.param("fallback_m_per_px", 0.0045))
        result = pipeline.process(frame, tracks, context(now, t, mpp))
        for alert in result.alerts:
            events.append((t, alert.level, alert.title))
        commands.extend(result.actions)
    return {
        "events": events,
        "commands": commands,
        "status": result.status_text if result else "",
        "level": result.level if result else "ok",
    }


def print_result(title: str, data: dict) -> None:
    print(f"\n=== {title} ===")
    if not data["events"]:
        print("  (không có cảnh báo)")
    seen: set[tuple[str, str]] = set()
    for t, level, alert_title in data["events"]:
        key = (level, alert_title)
        if key in seen:
            continue
        seen.add(key)
        print(f"  t={t:5.1f}s  [{level:8}] {alert_title}")
    mqtt = [
        f"{c.get('device')} <- {c.get('payload')}"
        for c in data["commands"]
        if c.get("type") == "mqtt"
    ]
    for command in dict.fromkeys(mqtt):
        print(f"  MQTT: {command}")
    print(f"  Trạng thái cuối: {data['status']} ({data['level']})")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    config = AppConfig.load()
    today = datetime.now().date()
    failures: list[str] = []

    balcony = config.camera("balcony")
    drying = config.camera("drying")
    medicine = config.camera("medicine")
    if not (balcony and drying and medicine):
        print("Thiếu camera mặc định trong config/cameras.json", file=sys.stderr)
        return 1

    child = run_pipeline(balcony, datetime.combine(today, dtime(15, 0)), 45)
    print_result("Luồng 1 – Trẻ nhỏ ở ban công", child)
    if not any(level == "critical" for _, level, _ in child["events"]):
        failures.append("Luồng 1 không phát cảnh báo critical")
    if not any(
        c.get("type") == "mqtt" and c.get("payload", {}).get("action") == "alarm"
        for c in child["commands"]
    ):
        failures.append("Luồng 1 không gửi lệnh MQTT bật còi")

    rain = run_pipeline(drying, datetime.combine(today, dtime(10, 0)), 40)
    print_result("Luồng 2 – Sân phơi khi mưa", rain)
    if not any(
        c.get("type") == "mqtt" and c.get("payload", {}).get("action") == "retract"
        for c in rain["commands"]
    ):
        failures.append("Luồng 2 không gửi lệnh MQTT thu giàn phơi")

    med = run_pipeline(medicine, datetime.combine(today, dtime(7, 5)), 30)
    print_result("Luồng 3 – Uống thuốc buổi sáng", med)
    if not any("Đã uống thuốc" in title for _, _, title in med["events"]):
        failures.append("Luồng 3 không ghi nhận hành vi uống thuốc")

    reminder_pipeline = build_pipeline(medicine)
    frame, _ = SceneSimulator("medicine").step(0)
    reminder = reminder_pipeline.process(
        frame, [], context(datetime.combine(today, dtime(8, 20)), 0.0, 0.007)
    )
    print("\n=== Luồng 3 – Nhắc khi quá giờ (08:20, chưa uống) ===")
    for alert in reminder.alerts:
        print(f"  [{alert.level}] {alert.title}")
    print(f"  Trạng thái: {reminder.status_text} ({reminder.level})")
    if not any("Chưa uống thuốc" in alert.title for alert in reminder.alerts):
        failures.append("Luồng 3 không nhắc khi quá khung giờ")

    print("\n" + "=" * 60)
    if failures:
        for failure in failures:
            print(f"THẤT BẠI: {failure}")
        return 1
    print("TẤT CẢ LUỒNG HOẠT ĐỘNG ĐÚNG")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
