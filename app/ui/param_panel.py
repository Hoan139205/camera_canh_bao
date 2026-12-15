"""Bảng tinh chỉnh thông số động của camera đang chọn."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QTime, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from ..config import PIPELINE_TITLES, ZONE_LABELS, CameraConfig

METRIC_LABELS: dict[str, str] = {
    "children": "trẻ",
    "adults": "người lớn",
    "m_per_px": "m/px",
    "clothes": "quần áo",
    "brightness": "độ sáng",
    "contrast": "tương phản",
    "rain": "mưa",
    "rain_source": "nguồn",
    "retracted": "đã thu",
    "person": "người",
    "medicine_box": "hộp thuốc",
    "cup": "cốc",
    "hand_on_box": "tay chạm hộp",
    "taken": "đã uống",
}

MUTED_STYLE = "color: #8ba0b6; font-size: 11px;"


def _parse_time(text: Any, fallback: str = "07:00") -> QTime:
    try:
        hour, minute = str(text).split(":")[:2]
        return QTime(int(hour), int(minute))
    except (ValueError, TypeError):
        hour, minute = fallback.split(":")
        return QTime(int(hour), int(minute))


class ParamPanel(QFrame):
    config_changed = Signal()
    edit_mode_toggled = Signal(bool)
    clear_zone_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ParamPanel")
        self._camera: CameraConfig | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(10)
        self._title = QLabel("Chọn một camera")
        self._title.setObjectName("PanelTitle")
        self._subtitle = QLabel("")
        self._subtitle.setStyleSheet(MUTED_STYLE)
        self._zone_label = QLabel("")
        self._zone_label.setStyleSheet(MUTED_STYLE)
        header.addWidget(self._title)
        header.addWidget(self._subtitle)
        header.addSpacing(8)
        header.addWidget(self._zone_label)
        header.addStretch(1)

        self._edit_check = QCheckBox("Vẽ vùng ROI")
        self._edit_check.setToolTip(
            "Bật rồi click chuột trái lên video để thêm đỉnh, chuột phải để khép vùng và lưu."
        )
        self._edit_check.toggled.connect(self.edit_mode_toggled.emit)
        self._clear_btn = QPushButton("Xoá vùng")
        self._clear_btn.clicked.connect(self.clear_zone_requested.emit)
        header.addWidget(self._edit_check)
        header.addWidget(self._clear_btn)
        layout.addLayout(header)

        self._body = QWidget(self)
        layout.addWidget(self._body, 1)

        self._metrics_label = QLabel("Đang chờ dữ liệu…")
        self._metrics_label.setStyleSheet(MUTED_STYLE)
        self._metrics_label.setWordWrap(True)
        layout.addWidget(self._metrics_label)

    # ------------------------------------------------------------------
    @property
    def camera(self) -> CameraConfig | None:
        return self._camera

    @property
    def edit_checked(self) -> bool:
        return self._edit_check.isChecked()

    def set_edit_checked(self, checked: bool) -> None:
        self._edit_check.blockSignals(True)
        self._edit_check.setChecked(checked)
        self._edit_check.blockSignals(False)

    # ------------------------------------------------------------------
    def set_camera(self, camera: CameraConfig | None) -> None:
        self._camera = camera
        if camera is None:
            self._title.setText("Chọn một camera")
            self._subtitle.setText("")
            self._zone_label.setText("")
            self._metrics_label.setText("")
            return
        self._title.setText(camera.name)
        self._subtitle.setText(PIPELINE_TITLES.get(camera.pipeline, ""))
        self._zone_label.setText(
            "· " + ZONE_LABELS.get(camera.zone_key, camera.zone_key)
        )
        self._metrics_label.setText("Đang chờ dữ liệu từ camera…")
        self.set_edit_checked(False)

        old = self._body
        self._body = QWidget(self)
        self.layout().replaceWidget(old, self._body)
        old.deleteLater()

        grid = QGridLayout(self._body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)

        if camera.pipeline == "child_danger":
            self._build_child(grid)
        elif camera.pipeline == "rain_clothes":
            self._build_rain(grid)
        else:
            self._build_medicine(grid)

        for column in range(4):
            grid.setColumnStretch(column, 1)

    # ------------------------------------------------------------------
    def _build_child(self, grid: QGridLayout) -> None:
        grid.addWidget(
            self._slider_control(
                "safe_radius_m", "Bán kính an toàn", 5, 40, scale=10, suffix=" m"
            ),
            0,
            0,
        )
        grid.addWidget(
            self._slider_control(
                "alert_delay_s", "Chờ trước khi báo động", 5, 100, scale=10, suffix=" s"
            ),
            0,
            1,
        )
        grid.addWidget(
            self._slider_control(
                "cooldown_s", "Chống lặp cảnh báo", 10, 180, suffix=" s"
            ),
            0,
            2,
        )
        checks = QWidget()
        row = QHBoxLayout(checks)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(18)
        row.addWidget(self._check_control("alarm_enabled", "Bật còi báo động (MQTT)"))
        row.addWidget(self._check_control("notify_enabled", "Gửi Telegram/Webhook"))
        row.addStretch(1)
        grid.addWidget(checks, 1, 0, 1, 3)

    def _build_rain(self, grid: QGridLayout) -> None:
        grid.addWidget(
            self._spin_control("min_clothes", "Số quần áo tối thiểu", 1, 10), 0, 0
        )
        grid.addWidget(
            self._slider_control(
                "brightness_threshold",
                "Ngưỡng độ sáng báo mưa",
                20,
                200,
                suffix="",
            ),
            0,
            1,
        )
        grid.addWidget(
            self._slider_control(
                "cooldown_s", "Chống lặp lệnh thu", 10, 180, suffix=" s"
            ),
            0,
            2,
        )
        checks = QWidget()
        row = QHBoxLayout(checks)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(18)
        row.addWidget(self._check_control("auto_action", "Tự động thu quần áo & đóng cửa"))
        row.addWidget(self._check_control("notify_enabled", "Gửi Telegram/Webhook"))
        row.addStretch(1)
        grid.addWidget(checks, 1, 0, 1, 3)

    def _build_medicine(self, grid: QGridLayout) -> None:
        slots = list(self._camera.param("slots", []) or [])
        self._camera.set_param("slots", slots)
        row_index = 0
        for slot in slots:
            label = QLabel(str(slot.get("name", "Liều")))
            label.setStyleSheet("font-weight: 600;")
            start = self._time_control(slot, "start")
            end = self._time_control(slot, "end")
            grid.addWidget(label, row_index, 0)
            grid.addWidget(start, row_index, 1)
            grid.addWidget(end, row_index, 2)
            row_index += 1

        grid.addWidget(
            self._spin_control("grace_min", "Ân hạn trước khi nhắc (phút)", 0, 120),
            row_index,
            0,
        )
        grid.addWidget(
            self._slider_control(
                "behavior_window_s",
                "Cửa sổ bắt hành vi uống thuốc",
                10,
                100,
                scale=10,
                suffix=" s",
            ),
            row_index,
            1,
        )
        checks = QWidget()
        row = QHBoxLayout(checks)
        row.setContentsMargins(0, 4, 0, 0)
        row.addWidget(self._check_control("notify_enabled", "Gửi Telegram/Webhook"))
        row.addStretch(1)
        grid.addWidget(checks, row_index + 1, 0, 1, 3)

    # ------------------------------------------------------------------
    def _slider_control(
        self,
        key: str,
        label: str,
        minimum: int,
        maximum: int,
        scale: int = 1,
        suffix: str = "",
    ) -> QWidget:
        camera = self._camera
        default = minimum / scale if scale > 1 else minimum
        raw = float(camera.param(key, default))
        container = QWidget()
        box = QVBoxLayout(container)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)

        top = QHBoxLayout()
        top.setSpacing(6)
        name = QLabel(label)
        name.setStyleSheet(MUTED_STYLE)
        value_label = QLabel()
        value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        value_label.setStyleSheet("font-weight: 600; font-size: 11px;")
        top.addWidget(name)
        top.addStretch(1)
        top.addWidget(value_label)

        slider = QSlider(Qt.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(int(round(raw * scale)))

        def format_value(value: float) -> str:
            return f"{value:.1f}{suffix}" if scale > 1 else f"{value:.0f}{suffix}"

        def on_change(value: int) -> None:
            real: float | int = round(value / scale, 2) if scale > 1 else int(value)
            value_label.setText(format_value(float(real)))
            camera.set_param(key, real)
            self.config_changed.emit()

        value_label.setText(format_value(raw))
        slider.valueChanged.connect(on_change)
        box.addLayout(top)
        box.addWidget(slider)
        return container

    def _spin_control(
        self, key: str, label: str, minimum: int, maximum: int, suffix: str = ""
    ) -> QWidget:
        camera = self._camera
        container = QWidget()
        box = QVBoxLayout(container)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        name = QLabel(label)
        name.setStyleSheet(MUTED_STYLE)
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(int(camera.param(key, minimum)))
        if suffix:
            spin.setSuffix(f" {suffix}")
        spin.valueChanged.connect(
            lambda value: (camera.set_param(key, int(value)), self.config_changed.emit())
        )
        box.addWidget(name)
        box.addWidget(spin)
        return container

    def _check_control(self, key: str, label: str) -> QCheckBox:
        camera = self._camera
        box = QCheckBox(label)
        box.setChecked(bool(camera.param(key, False)))
        box.toggled.connect(
            lambda value: (camera.set_param(key, bool(value)), self.config_changed.emit())
        )
        return box

    def _time_control(self, slot: dict, part: str) -> QTimeEdit:
        camera = self._camera
        editor = QTimeEdit()
        editor.setDisplayFormat("HH:mm")
        editor.setTime(_parse_time(slot.get(part), "07:00" if part == "start" else "08:00"))

        def on_change(value: QTime) -> None:
            slot[part] = value.toString("HH:mm")
            camera.set_param("slots", list(camera.param("slots", [])))
            self.config_changed.emit()

        editor.timeChanged.connect(on_change)
        return editor

    # ------------------------------------------------------------------
    def update_metrics(self, metrics: dict[str, Any] | None) -> None:
        if not metrics:
            return
        parts: list[str] = []
        for key, value in metrics.items():
            label = METRIC_LABELS.get(key, key)
            if isinstance(value, bool):
                text = "có" if value else "không"
            elif isinstance(value, float):
                text = f"{value:.2f}"
            elif isinstance(value, (list, tuple)):
                text = ", ".join(str(item) for item in value) or "—"
            elif value is None:
                text = "—"
            else:
                text = str(value)
            parts.append(f"{label}: {text}")
        self._metrics_label.setText("  •  ".join(parts))
