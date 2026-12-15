"""Cầu nối phần cứng: MQTT tới ESP32 / relay, nhận dữ liệu cảm biến.

Nếu chưa bật MQTT hoặc thiếu ``paho-mqtt``, mọi lệnh được ghi log ở chế độ
mô phỏng — UI vẫn chạy và hiển thị đúng luồng quyết định.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from typing import Any, Callable

try:  # pragma: no cover - tuỳ môi trường
    import paho.mqtt.client as mqtt_client

    HAVE_PAHO = True
except Exception:  # pragma: no cover
    mqtt_client = None
    HAVE_PAHO = False


class HardwareBridge:
    def __init__(
        self,
        mqtt_settings: dict[str, Any],
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        self.settings = dict(mqtt_settings or {})
        self._lock = threading.Lock()
        self._client: Any = None
        self._connected = False
        self._sensors: dict[str, dict[str, Any]] = {}
        self._last_error = ""
        self._on_log = on_log
        self.last_commands: deque[dict[str, Any]] = deque(maxlen=20)

    # ------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("enabled"))

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def status(self) -> str:
        if not self.enabled:
            return "MQTT tắt (mô phỏng)"
        if not HAVE_PAHO:
            return "MQTT lỗi: chưa cài paho-mqtt"
        if self._connected:
            return f"MQTT {self.settings.get('host')}:{self.settings.get('port')}"
        return f"MQTT đang kết nối… {self._last_error}".strip()

    # ------------------------------------------------------------------
    def start(self) -> None:
        if not self.enabled:
            self._log("MQTT đang tắt – lệnh phần cứng chỉ được ghi log")
            return
        if not HAVE_PAHO:
            self._log("Thiếu paho-mqtt – không thể kết nối broker")
            return
        try:
            client = mqtt_client.Client(
                mqtt_client.CallbackAPIVersion.VERSION2,
                client_id="home-camera-monitor",
            )
        except (AttributeError, TypeError):  # paho-mqtt 1.x
            client = mqtt_client.Client(client_id="home-camera-monitor")

        username = self.settings.get("username") or None
        if username:
            client.username_pw_set(username, self.settings.get("password") or None)

        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        self._client = client
        try:
            client.connect_async(
                str(self.settings.get("host", "localhost")),
                int(self.settings.get("port", 1883)),
                keepalive=30,
            )
            client.loop_start()
        except Exception as exc:  # pragma: no cover
            self._last_error = str(exc)
            self._log(f"Không kết nối được MQTT: {exc}")

    def stop(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
        self._connected = False

    # ------------------------------------------------------------------
    def send_command(self, device: str, payload: dict[str, Any]) -> bool:
        topic = str(self.settings.get("command_topic", "home/actuators/{device}/cmd")).format(
            device=device
        )
        message = json.dumps(payload, ensure_ascii=False)
        command = {"topic": topic, "payload": payload, "ts": time.time()}
        with self._lock:
            self.last_commands.append(command)
        sent = False
        if self._client is not None and self._connected:
            try:
                self._client.publish(topic, message, qos=1)
                sent = True
            except Exception as exc:  # pragma: no cover
                self._last_error = str(exc)
        self._log(f"MQTT → {topic}: {message}" if sent else f"[mô phỏng] MQTT → {topic}: {message}")
        return sent

    # ------------------------------------------------------------------
    def sensor_snapshot(self) -> dict[str, dict[str, Any]]:
        now = time.time()
        with self._lock:
            return {
                name: {
                    "value": data.get("value"),
                    "age_s": max(0.0, now - float(data.get("ts", 0.0))),
                    "topic": data.get("topic", ""),
                }
                for name, data in self._sensors.items()
            }

    def inject_sensor(self, name: str, value: Any) -> None:
        """Dùng cho test/mô phỏng cảm biến."""
        with self._lock:
            self._sensors[name] = {"value": value, "ts": time.time(), "topic": "manual"}

    # ------------------------------------------------------------------
    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        self._connected = int(reason_code) == 0 if not isinstance(reason_code, str) else reason_code == "Success"
        topic = self.settings.get("sensor_topic") or "home/sensors/#"
        if self._connected:
            client.subscribe(topic, qos=0)
            self._log(f"MQTT đã kết nối, subscribe {topic}")
        else:
            self._last_error = f"connect code {reason_code}"
            self._log(f"MQTT từ chối kết nối: {reason_code}")

    def _on_disconnect(self, client, userdata, flags=None, reason_code=None, properties=None) -> None:
        self._connected = False
        self._log("MQTT mất kết nối")

    def _on_message(self, client, userdata, message) -> None:
        topic = str(getattr(message, "topic", ""))
        try:
            raw = message.payload.decode("utf-8", errors="ignore").strip()
        except Exception:
            return
        value: Any = raw
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            try:
                value = float(raw)
            except ValueError:
                value = raw
        if isinstance(value, dict):
            value = value.get("value", value)

        name = "rain" if "rain" in topic.lower() else topic.rsplit("/", 1)[-1]
        with self._lock:
            self._sensors[name] = {"value": value, "ts": time.time(), "topic": topic}
        self._log(f"MQTT ← {topic}: {value}")

    def _log(self, text: str) -> None:
        if self._on_log:
            try:
                self._on_log(text)
            except Exception:
                pass
