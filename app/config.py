"""Cấu hình ứng dụng: camera, nguồn video, vùng ROI và tham số động.

Toàn bộ cấu hình được đọc/ghi trong một file JSON duy nhất
(``config/cameras.json``). Vùng ROI được lưu dạng toạ độ chuẩn hoá 0..1
theo kích thước khung hình nên không bị lệch khi đổi độ phân giải camera.
"""

from __future__ import annotations

import copy
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = APP_ROOT / "config" / "cameras.json"
SNAPSHOT_DIR = APP_ROOT / "snapshots"

PIPELINE_TITLES: dict[str, str] = {
    "child_danger": "Giám sát trẻ nhỏ tại khu vực nguy hiểm",
    "rain_clothes": "Tự động thu quần áo / đóng cửa sổ khi mưa",
    "medicine": "Nhắc nhở uống thuốc đúng giờ",
}

ZONE_LABELS: dict[str, str] = {
    "danger_zone": "Vùng nguy hiểm",
    "drying_zone": "Vùng giàn phơi",
    "medicine_zone": "Vùng bàn thuốc",
}

PIPELINE_ZONE: dict[str, str] = {
    "child_danger": "danger_zone",
    "rain_clothes": "drying_zone",
    "medicine": "medicine_zone",
}

DEFAULT_ZONES: dict[str, dict[str, list[list[float]]]] = {
    "child_danger": {
        "danger_zone": [[0.60, 0.30], [0.985, 0.30], [0.985, 0.93], [0.60, 0.93]]
    },
    "rain_clothes": {
        "drying_zone": [[0.05, 0.06], [0.70, 0.06], [0.70, 0.55], [0.05, 0.55]]
    },
    "medicine": {
        "medicine_zone": [[0.28, 0.52], [0.78, 0.52], [0.78, 0.96], [0.28, 0.96]]
    },
}

DEFAULT_PARAMS: dict[str, dict[str, Any]] = {
    "child_danger": {
        "safe_radius_m": 1.5,
        "alert_delay_s": 2.0,
        "cooldown_s": 40.0,
        "child_height_m": 0.95,
        "adult_height_m": 1.70,
        "alarm_enabled": True,
        "notify_enabled": True,
        "fallback_m_per_px": 0.0045,
        "alarm_device": "living_room_speaker",
        "alert_on_all_persons": False,
    },
    "rain_clothes": {
        "min_clothes": 1,
        "brightness_threshold": 80.0,
        "auto_action": True,
        "notify_enabled": True,
        "cooldown_s": 60.0,
        "sensor_timeout_s": 30.0,
        "fallback_m_per_px": 0.0045,
        "retract_device": "balcony_dryer",
    },
    "medicine": {
        "slots": [
            {"name": "Sáng", "start": "07:00", "end": "08:00"},
            {"name": "Trưa", "start": "12:00", "end": "13:00"},
            {"name": "Tối", "start": "19:00", "end": "20:00"},
        ],
        "grace_min": 15,
        "behavior_window_s": 3.0,
        "notify_enabled": True,
        "fallback_m_per_px": 0.0045,
    },
}

DEFAULT_SOURCE: dict[str, Any] = {"type": "demo", "value": "", "fps": 15}


def _default_app_settings() -> dict[str, Any]:
    return {
        "demo_mode": True,
        "fps_limit": 15,
        "snapshot_dir": str(SNAPSHOT_DIR),
        "mqtt": {
            "enabled": False,
            "host": "localhost",
            "port": 1883,
            "username": "",
            "password": "",
            "command_topic": "home/actuators/{device}/cmd",
            "sensor_topic": "home/sensors/#",
        },
        "telegram": {
            "enabled": False,
            "bot_token_env": "TELEGRAM_BOT_TOKEN",
            "chat_id_env": "TELEGRAM_CHAT_ID",
        },
        "webhook_url": "",
        "models": {"pose": "models/yolo11n-pose.pt", "detect": "models/yolo11n.pt"},
    }


def _default_camera(
    cam_id: str,
    name: str,
    pipeline: str,
    demo_value: str,
) -> dict[str, Any]:
    return {
        "id": cam_id,
        "name": name,
        "pipeline": pipeline,
        "enabled": True,
        "source": {**DEFAULT_SOURCE, "type": "demo", "value": demo_value},
        "zones": copy.deepcopy(DEFAULT_ZONES[pipeline]),
        "params": copy.deepcopy(DEFAULT_PARAMS[pipeline]),
    }


def default_config() -> dict[str, Any]:
    """Cấu hình mặc định: 3 camera, mỗi camera một luồng xử lý riêng."""
    return {
        "version": 1,
        "app": _default_app_settings(),
        "cameras": [
            _default_camera("balcony", "Ban công / Cầu thang", "child_danger", "child"),
            _default_camera("drying", "Sân phơi", "rain_clothes", "rain"),
            _default_camera("medicine", "Bàn uống nước", "medicine", "medicine"),
        ],
    }


def normalize_camera(raw: dict[str, Any]) -> dict[str, Any]:
    """Điền các giá trị mặc định còn thiếu cho một camera."""
    pipeline = raw.get("pipeline", "child_danger")
    base = _default_camera(
        raw.get("id", "camera"),
        raw.get("name", "Camera"),
        pipeline,
        raw.get("source", {}).get("value", ""),
    )
    data = {**base, **raw}
    data["source"] = {**DEFAULT_SOURCE, **raw.get("source", {})}
    data["zones"] = {
        **_default_camera("x", "x", pipeline, "")["zones"],
        **{k: v for k, v in raw.get("zones", {}).items()},
    }
    data["params"] = {**copy.deepcopy(DEFAULT_PARAMS[pipeline]), **raw.get("params", {})}
    return data


@dataclass
class CameraConfig:
    """Cấu hình của một góc camera (dùng chung giữa UI và worker thread)."""

    data: dict[str, Any]

    def __post_init__(self) -> None:
        self.data = normalize_camera(self.data)

    @property
    def id(self) -> str:
        return str(self.data["id"])

    @property
    def name(self) -> str:
        return str(self.data["name"])

    @property
    def pipeline(self) -> str:
        return str(self.data["pipeline"])

    @property
    def enabled(self) -> bool:
        return bool(self.data.get("enabled", True))

    @property
    def source(self) -> dict[str, Any]:
        return self.data["source"]

    @property
    def zones(self) -> dict[str, list[list[float]]]:
        return self.data["zones"]

    @property
    def params(self) -> dict[str, Any]:
        return self.data["params"]

    @property
    def zone_key(self) -> str:
        return PIPELINE_ZONE.get(self.pipeline, "danger_zone")

    def param(self, key: str, default: Any = None) -> Any:
        value = self.params.get(key, DEFAULT_PARAMS[self.pipeline].get(key, default))
        return default if value is None else value

    def set_param(self, key: str, value: Any) -> None:
        self.params[key] = value

    def zone(self, key: str | None = None) -> list[list[float]]:
        key = key or self.zone_key
        points = self.zones.get(key, [])
        return [[float(p[0]), float(p[1])] for p in points if len(p) >= 2]

    def set_zone(self, points: list[list[float]], key: str | None = None) -> None:
        """points: toạ độ chuẩn hoá 0..1."""
        self.zones[key or self.zone_key] = [
            [round(float(x), 5), round(float(y), 5)] for x, y in points
        ]

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)


@dataclass
class AppConfig:
    """Cấu hình toàn ứng dụng + danh sách camera."""

    path: Path
    data: dict[str, Any]
    cameras: list[CameraConfig] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path | str | None = None) -> "AppConfig":
        path = Path(path) if path else DEFAULT_CONFIG_PATH
        data: dict[str, Any]
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                backup = path.with_suffix(f".broken.{int(time.time())}.json")
                try:
                    shutil.copy2(path, backup)
                except OSError:
                    pass
                print(f"[config] Không đọc được {path}: {exc} -> dùng cấu hình mặc định")
                data = default_config()
        else:
            data = default_config()

        default_app = _default_app_settings()
        merged_app = {**default_app, **data.get("app", {})}
        merged_app["mqtt"] = {**default_app["mqtt"], **data.get("app", {}).get("mqtt", {})}
        merged_app["telegram"] = {
            **default_app["telegram"],
            **data.get("app", {}).get("telegram", {}),
        }
        merged_app["models"] = {
            **default_app["models"],
            **data.get("app", {}).get("models", {}),
        }
        data["app"] = merged_app

        raw_cameras = data.get("cameras") or default_config()["cameras"]
        cameras = [CameraConfig(cam) for cam in raw_cameras]
        cfg = cls(path=path, data=data, cameras=cameras)
        return cfg

    @property
    def app_settings(self) -> dict[str, Any]:
        return self.data["app"]

    @property
    def mqtt(self) -> dict[str, Any]:
        return self.data["app"]["mqtt"]

    @property
    def telegram(self) -> dict[str, Any]:
        return self.data["app"]["telegram"]

    @property
    def models(self) -> dict[str, Any]:
        return self.data["app"]["models"]

    @property
    def is_demo_mode(self) -> bool:
        if "demo_mode" in self.data.get("app", {}):
            return bool(self.data["app"]["demo_mode"])
        cam = self.camera("balcony")
        return (cam.source.get("type", "demo") == "demo") if cam else True

    def set_demo_mode(self, enabled: bool) -> None:
        self.data.setdefault("app", {})["demo_mode"] = enabled
        cam = self.camera("balcony")
        if cam is not None:
            if not enabled:
                if cam.source.get("type") == "demo":
                    cam.data["_demo_source_backup"] = copy.deepcopy(cam.source)
                cam.source["type"] = "usb"
                cam.source["value"] = "0"
            else:
                backup = cam.data.get("_demo_source_backup")
                if isinstance(backup, dict) and backup.get("type") == "demo":
                    cam.source.clear()
                    cam.source.update(copy.deepcopy(backup))
                else:
                    cam.source["type"] = "demo"
                    cam.source["value"] = "child"

    @property
    def fps_limit(self) -> float:
        try:
            return max(1.0, float(self.data["app"].get("fps_limit", 15)))
        except (TypeError, ValueError):
            return 15.0

    def camera(self, cam_id: str) -> CameraConfig | None:
        for cam in self.cameras:
            if cam.id == cam_id:
                return cam
        return None

    def snapshot_dir(self) -> Path:
        raw = self.data["app"].get("snapshot_dir") or str(SNAPSHOT_DIR)
        directory = Path(raw)
        if not directory.is_absolute():
            directory = APP_ROOT / directory
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def save(self) -> None:
        self.data["cameras"] = [cam.to_dict() for cam in self.cameras]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(self.path)
