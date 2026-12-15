"""Gửi cảnh báo nền: Telegram Bot API (kèm ảnh) và HTTP webhook.

Không chặn camera worker: alert được đẩy vào hàng đợi và gửi bởi thread riêng.
Khi chưa cấu hình token, mọi cảnh báo được ghi vào ``snapshots/alerts.log``.
"""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

from ..core.types import Alert


class NotifierService:
    def __init__(
        self,
        telegram_settings: dict[str, Any],
        webhook_url: str = "",
        log_dir: Path | None = None,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        self.settings = dict(telegram_settings or {})
        self.webhook_url = webhook_url or ""
        self.log_dir = Path(log_dir) if log_dir else Path("snapshots")
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._queue: queue.Queue[Alert | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = False
        self._on_log = on_log
        self.last_error = ""
        self.sent_count = 0

    # ------------------------------------------------------------------
    @property
    def can_send(self) -> bool:
        token, chat_id = self._credentials()
        return bool(self.settings.get("enabled") and token and chat_id)

    @property
    def status(self) -> str:
        if self.can_send:
            return "Telegram: đã cấu hình"
        if self.webhook_url:
            return "Webhook: đã cấu hình"
        return "Thông báo: ghi log cục bộ"

    def _credentials(self) -> tuple[str, str]:
        token = os.environ.get(str(self.settings.get("bot_token_env", "TELEGRAM_BOT_TOKEN")), "")
        chat_id = os.environ.get(str(self.settings.get("chat_id_env", "TELEGRAM_CHAT_ID")), "")
        return token.strip(), chat_id.strip()

    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="notifier", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop = True
        self._queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def notify(self, alert: Alert) -> None:
        self._queue.put(alert)

    # ------------------------------------------------------------------
    def _run(self) -> None:
        while not self._stop:
            try:
                alert = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if alert is None:
                break
            try:
                self._deliver(alert)
            except Exception as exc:  # pragma: no cover
                self.last_error = str(exc)
                self._log(f"Gửi cảnh báo lỗi: {exc}")

    def _deliver(self, alert: Alert) -> None:
        self._append_log(alert)
        token, chat_id = self._credentials()
        delivered = False
        if self.settings.get("enabled") and token and chat_id:
            delivered = self._send_telegram(token, chat_id, alert)
        if self.webhook_url:
            delivered = self._send_webhook(alert) or delivered
        self.sent_count += 1
        if not delivered:
            self._log(f"[cục bộ] {alert.title}: {alert.message}")

    def _append_log(self, alert: Alert) -> None:
        line = (
            f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{alert.level.upper()}] "
            f"{alert.camera_name} | {alert.title} | {alert.message}"
            f"{' | ảnh: ' + alert.snapshot if alert.snapshot else ''}\n"
        )
        try:
            with (self.log_dir / "alerts.log").open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass

    # ------------------------------------------------------------------
    def _send_telegram(self, token: str, chat_id: str, alert: Alert) -> bool:
        caption = f"[{alert.level.upper()}] {alert.title}\n{alert.message}"
        caption = caption[:1000]
        if alert.snapshot and Path(alert.snapshot).exists():
            return self._telegram_request(
                token, "sendPhoto", chat_id, caption, Path(alert.snapshot)
            )
        return self._telegram_request(token, "sendMessage", chat_id, caption, None)

    def _telegram_request(
        self, token: str, method: str, chat_id: str, caption: str, photo: Path | None
    ) -> bool:
        boundary = uuid.uuid4().hex
        body = bytearray()

        def add_field(name: str, value: str) -> None:
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
            body.extend(str(value).encode())
            body.extend(b"\r\n")

        add_field("chat_id", chat_id)
        add_field("caption" if photo else "text", caption)
        if photo is not None:
            mime = mimetypes.guess_type(photo.name)[0] or "image/jpeg"
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(
                (
                    f'Content-Disposition: form-data; name="photo"; filename="{photo.name}"\r\n'
                    f"Content-Type: {mime}\r\n\r\n"
                ).encode()
            )
            body.extend(photo.read_bytes())
            body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())

        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                ok = 200 <= response.status < 300
            self._log(f"Telegram đã gửi: {caption.splitlines()[0]}")
            return ok
        except (urllib.error.URLError, OSError) as exc:
            self.last_error = str(exc)
            self._log(f"Telegram lỗi: {exc}")
            return False

    # ------------------------------------------------------------------
    def _send_webhook(self, alert: Alert) -> bool:
        payload = {
            "camera_id": alert.camera_id,
            "camera_name": alert.camera_name,
            "pipeline": alert.pipeline,
            "level": alert.level,
            "title": alert.title,
            "message": alert.message,
            "snapshot": alert.snapshot,
            "extra": alert.extra,
            "ts": time.time(),
        }
        request = urllib.request.Request(
            self.webhook_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                return 200 <= response.status < 300
        except (urllib.error.URLError, OSError) as exc:
            self.last_error = str(exc)
            self._log(f"Webhook lỗi: {exc}")
            return False

    def _log(self, text: str) -> None:
        if self._on_log:
            try:
                self._on_log(text)
            except Exception:
                pass
