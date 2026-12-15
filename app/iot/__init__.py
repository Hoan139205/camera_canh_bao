"""Kết nối phần cứng (MQTT) và thông báo (Telegram/Webhook)."""

from .hardware import HardwareBridge
from .notifier import NotifierService

__all__ = ["HardwareBridge", "NotifierService"]
