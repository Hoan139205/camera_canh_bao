"""Cửa sổ chính: sidebar camera, lưới video, bảng tham số, luồng cảnh báo."""

from __future__ import annotations

import time

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import PIPELINE_TITLES, AppConfig, CameraConfig
from ..core.worker import CameraWorker, FramePacket
from ..iot import HardwareBridge, NotifierService
from .param_panel import ParamPanel
from .theme import LEVEL_COLORS, MUTED
from .video_canvas import VideoCanvas

SOURCE_OPTIONS = [
    ("Mô phỏng (demo)", "demo"),
    ("Video test (.mp4)", "file"),
    ("RTSP / HTTP", "rtsp"),
    ("USB Webcam", "usb"),
]


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig) -> None:
        super().__init__()
        self.config = config
        self._workers: dict[str, CameraWorker] = {}
        self._canvases: dict[str, VideoCanvas] = {}
        self._camera_items: dict[str, QListWidgetItem] = {}
        self._levels: dict[str, str] = {}
        self._active_id: str | None = None
        self._overview = True

        self._bridge = HardwareBridge(
            config.mqtt, on_log=lambda text: self._log_line("mqtt", text)
        )
        self._notifier = NotifierService(
            config.telegram,
            str(config.app_settings.get("webhook_url", "")),
            config.snapshot_dir(),
            on_log=lambda text: self._log_line("notify", text),
        )

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_config)

        self.setWindowTitle("Camera An Toàn Gia Đình")
        self.resize(1500, 930)
        self._build_ui()
        self._create_canvases()

        self._bridge.start()
        self._notifier.start()
        self._start_workers()
        self._show_overview()

        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._refresh_status)
        self._status_timer.start(2000)
        self._refresh_status()

    # ------------------------------------------------------------------
    # Dựng giao diện
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        root.addWidget(self._build_sidebar())

        center = QWidget()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        title = QLabel("TRUNG TÂM GIÁM SÁT")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self._ai_chip = self._chip("AI: đang nạp…")
        self._mqtt_chip = self._chip("MQTT: —")
        self._notify_chip = self._chip("Thông báo: —")
        header.addWidget(self._ai_chip)
        header.addWidget(self._mqtt_chip)
        header.addWidget(self._notify_chip)
        center_layout.addLayout(header)

        self._video_area = QWidget()
        self._grid = QGridLayout(self._video_area)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        self._grid.setRowStretch(0, 1)
        self._grid.setRowStretch(1, 1)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1)
        center_layout.addWidget(self._video_area, 1)

        self.param_panel = ParamPanel()
        self.param_panel.setVisible(False)
        self.param_panel.config_changed.connect(self._schedule_save)
        self.param_panel.edit_mode_toggled.connect(self._on_edit_toggled)
        self.param_panel.clear_zone_requested.connect(self._clear_zone)
        center_layout.addWidget(self.param_panel)

        root.addWidget(center, 1)
        root.addWidget(self._build_right_panel())

        self.setCentralWidget(central)
        self.statusBar().showMessage("Sẵn sàng")

    def _chip(self, text: str) -> QLabel:
        chip = QLabel(text)
        chip.setStyleSheet(
            f"background: #16202c; border: 1px solid #22303f; border-radius: 9px;"
            f" padding: 4px 10px; color: {MUTED}; font-size: 11px;"
        )
        return chip

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(272)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(8)

        brand = QLabel("CAMERA AN TOÀN")
        brand.setObjectName("Brand")
        subtitle = QLabel("AI tại chỗ · 3 luồng giám sát")
        subtitle.setObjectName("BrandSub")
        layout.addWidget(brand)
        layout.addWidget(subtitle)
        layout.addSpacing(8)

        section = QLabel("GÓC CAMERA")
        section.setObjectName("SectionTitle")
        layout.addWidget(section)

        self.camera_list = QListWidget()
        self.camera_list.addItem(QListWidgetItem("▦   Tổng quan (4 màn hình)"))
        for camera in self.config.cameras:
            item = QListWidgetItem(f"●   {camera.name}")
            item.setToolTip(PIPELINE_TITLES.get(camera.pipeline, camera.pipeline))
            self.camera_list.addItem(item)
            self._camera_items[camera.id] = item
        self.camera_list.currentRowChanged.connect(self._on_camera_row)
        layout.addWidget(self.camera_list, 1)

        layout.addSpacing(6)
        source_title = QLabel("NGUỒN DỮ LIỆU")
        source_title.setObjectName("SectionTitle")
        layout.addWidget(source_title)

        self.source_combo = QComboBox()
        for label, value in SOURCE_OPTIONS:
            self.source_combo.addItem(label, value)
        self.source_combo.currentIndexChanged.connect(self._update_source_hint)
        layout.addWidget(self.source_combo)

        self.source_value = QLineEdit()
        layout.addWidget(self.source_value)

        self.browse_btn = QPushButton("Chọn file video…")
        self.browse_btn.clicked.connect(self._browse_file)
        self.browse_btn.setVisible(False)
        layout.addWidget(self.browse_btn)

        self.apply_btn = QPushButton("Áp dụng nguồn")
        self.apply_btn.setObjectName("Primary")
        self.apply_btn.clicked.connect(self._apply_source)
        layout.addWidget(self.apply_btn)

        self.source_note = QLabel("Chọn một camera để đổi nguồn.")
        self.source_note.setObjectName("BrandSub")
        self.source_note.setWordWrap(True)
        layout.addWidget(self.source_note)

        self.model_note = QLabel("Model: chưa nạp")
        self.model_note.setObjectName("BrandSub")
        self.model_note.setWordWrap(True)
        layout.addWidget(self.model_note)
        return sidebar

    def _build_right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("RightPanel")
        panel.setFixedWidth(330)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(8)

        title = QLabel("CẢNH BÁO & SỰ KIỆN")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        self.alert_list = QListWidget()
        self.alert_list.setWordWrap(True)
        self.alert_list.setSpacing(2)
        layout.addWidget(self.alert_list, 3)

        log_title = QLabel("NHẬT KÝ HỆ THỐNG")
        log_title.setObjectName("SectionTitle")
        layout.addWidget(log_title)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(600)
        layout.addWidget(self.log_view, 2)
        return panel

    # ------------------------------------------------------------------
    # Camera canvases & workers
    # ------------------------------------------------------------------
    def _create_canvases(self) -> None:
        for camera in self.config.cameras:
            canvas = VideoCanvas(camera)
            canvas.polygon_committed.connect(self._on_polygon_committed)
            self._canvases[camera.id] = canvas

    def _start_workers(self) -> None:
        for camera in self.config.cameras:
            if camera.enabled:
                self._start_worker(camera)

    def _start_worker(self, camera: CameraConfig) -> None:
        worker = CameraWorker(camera, self.config, self._bridge, self._notifier, parent=self)
        worker.frame_ready.connect(self._on_frame)
        worker.alert_ready.connect(self._on_alert)
        worker.log.connect(self._on_worker_log)
        self._workers[camera.id] = worker
        worker.start()

    def _restart_worker(self, camera_id: str) -> None:
        previous = self._workers.pop(camera_id, None)
        if previous is not None:
            previous.stop()
        camera = self.config.camera(camera_id)
        if camera is not None and camera.enabled:
            self._start_worker(camera)

    # ------------------------------------------------------------------
    # Điều hướng
    # ------------------------------------------------------------------
    def _current_camera(self) -> CameraConfig | None:
        return self.config.camera(self._active_id) if self._active_id else None

    def _on_camera_row(self, row: int) -> None:
        if row <= 0:
            self._show_overview()
            return
        index = row - 1
        if 0 <= index < len(self.config.cameras):
            self._show_camera(self.config.cameras[index].id)

    def _clear_grid(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)

    def _show_overview(self) -> None:
        self._overview = True
        self._active_id = None
        self._clear_grid()
        ids = [camera.id for camera in self.config.cameras][:3]
        for index, camera_id in enumerate(ids):
            self._grid.addWidget(self._canvases[camera_id], index // 2, index % 2)
        if len(ids) < 4:
            placeholder = QLabel(
                "Kênh trống\nThêm camera trong config/cameras.json"
            )
            placeholder.setAlignment(Qt.AlignCenter)
            placeholder.setStyleSheet(
                "background: #0e141c; border: 1px dashed #22303f; border-radius: 12px;"
                " color: #5a6b7d; font-size: 12px;"
            )
            self._grid.addWidget(placeholder, 3 // 2, 3 % 2)
        self.camera_list.setCurrentRow(0)
        self.param_panel.setVisible(False)
        self.param_panel.set_camera(None)
        for canvas in self._canvases.values():
            canvas.set_edit_mode(False)
        self._set_source_enabled(False)
        self.source_note.setText("Chọn một camera ở danh sách bên trái để đổi nguồn và tinh chỉnh.")

    def _show_camera(self, camera_id: str) -> None:
        camera = self.config.camera(camera_id)
        if camera is None:
            return
        self._overview = False
        self._active_id = camera_id
        self._clear_grid()
        self._grid.addWidget(self._canvases[camera_id], 0, 0, 2, 2)
        self.param_panel.setVisible(True)
        self.param_panel.set_camera(camera)
        self._set_source_enabled(True)
        self._load_source_fields(camera)
        row = self.config.cameras.index(camera) + 1
        if self.camera_list.currentRow() != row:
            self.camera_list.blockSignals(True)
            self.camera_list.setCurrentRow(row)
            self.camera_list.blockSignals(False)
        self._canvases[camera_id].set_edit_mode(False)

    def _set_source_enabled(self, enabled: bool) -> None:
        for widget in (
            self.source_combo,
            self.source_value,
            self.apply_btn,
        ):
            widget.setEnabled(enabled)
        self.browse_btn.setEnabled(enabled)
        self.apply_btn.setVisible(enabled)

    # ------------------------------------------------------------------
    # Nguồn dữ liệu
    # ------------------------------------------------------------------
    def _load_source_fields(self, camera: CameraConfig) -> None:
        self.source_combo.blockSignals(True)
        index = self.source_combo.findData(camera.source.get("type", "demo"))
        self.source_combo.setCurrentIndex(max(0, index))
        self.source_combo.blockSignals(False)
        self.source_value.setText(str(camera.source.get("value", "")))
        self._update_source_hint()

    def _update_source_hint(self) -> None:
        source_type = self.source_combo.currentData()
        self.browse_btn.setVisible(source_type == "file")
        if source_type == "demo":
            self.source_value.setPlaceholderText("child | rain | medicine")
            self.source_note.setText(
                "Mô phỏng sinh cảnh và detection tổng hợp: xem trước toàn bộ luồng cảnh báo."
            )
        elif source_type == "file":
            self.source_value.setPlaceholderText("Đường dẫn file .mp4")
            self.source_note.setText("Video test được phát lặp lại để giả lập tình huống.")
        elif source_type == "rtsp":
            self.source_value.setPlaceholderText("rtsp://user:pass@192.168.1.10:554/stream")
            self.source_note.setText("Camera IP qua RTSP/HTTP; tự kết nối lại khi mất tín hiệu.")
        else:
            self.source_value.setPlaceholderText("Chỉ số webcam: 0, 1, 2…")
            self.source_note.setText("Webcam USB cắm trực tiếp vào máy tính.")

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn video test",
            "",
            "Video (*.mp4 *.avi *.mkv *.mov *.m4v);;Tất cả file (*)",
        )
        if path:
            self.source_combo.setCurrentIndex(self.source_combo.findData("file"))
            self.source_value.setText(path)

    def _apply_source(self) -> None:
        camera = self._current_camera()
        if camera is None:
            return
        camera.source["type"] = str(self.source_combo.currentData())
        camera.source["value"] = self.source_value.text().strip()
        self._save_config()
        self._restart_worker(camera.id)
        label = self.source_combo.currentText()
        self._log_line(
            "info",
            f"{camera.name}: chuyển nguồn sang {label} ({camera.source['value'] or 'mặc định'})",
        )
        self.param_panel.update_metrics(None)

    # ------------------------------------------------------------------
    # ROI
    # ------------------------------------------------------------------
    def _on_edit_toggled(self, enabled: bool) -> None:
        if self._overview or self._active_id is None:
            self.param_panel.set_edit_checked(False)
            return
        self._canvases[self._active_id].set_edit_mode(enabled)

    def _on_polygon_committed(self, camera_id: str, zone_key: str, points: list) -> None:
        camera = self.config.camera(camera_id)
        if camera is None:
            return
        camera.set_zone(points, zone_key)
        self._save_config()
        canvas = self._canvases.get(camera_id)
        if canvas is not None:
            canvas.update()
        self._log_line(
            "info",
            f"{camera.name}: đã lưu vùng {zone_key} với {len(points)} đỉnh vào config.json",
        )

    def _clear_zone(self) -> None:
        camera = self._current_camera()
        if camera is None:
            return
        camera.set_zone([])
        self._save_config()
        canvas = self._canvases.get(camera.id)
        if canvas is not None:
            canvas.update()
        self._log_line("warning", f"{camera.name}: đã xoá vùng ROI")

    # ------------------------------------------------------------------
    # Luồng dữ liệu từ worker
    # ------------------------------------------------------------------
    def _on_frame(self, packet: FramePacket) -> None:
        canvas = self._canvases.get(packet.camera_id)
        if canvas is not None:
            canvas.set_packet(packet)
        self._levels[packet.camera_id] = packet.level
        if not self._overview and self._active_id == packet.camera_id:
            self.param_panel.update_metrics(packet.metrics)

    def _on_alert(self, alert) -> None:
        stamp = time.strftime("%H:%M:%S")
        item = QListWidgetItem(f"{stamp}  ·  {alert.camera_name}\n{alert.title}")
        item.setForeground(QColor(LEVEL_COLORS.get(alert.level, "#e7eef7")))
        self.alert_list.insertItem(0, item)
        while self.alert_list.count() > 120:
            self.alert_list.takeItem(self.alert_list.count() - 1)
        self.statusBar().showMessage(f"{alert.camera_name}: {alert.title}", 8000)
        self._log_line(alert.level, f"{alert.camera_name}: {alert.title} – {alert.message}")

    def _on_worker_log(self, camera_id: str, level: str, message: str) -> None:
        camera = self.config.camera(camera_id)
        name = camera.name if camera else camera_id
        self._log_line(level, f"{name}: {message}")

    def _log_line(self, level: str, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        prefix = {
            "critical": "!!",
            "error": "!!",
            "warning": "!",
            "action": "→",
            "info": "·",
        }.get(level, "·")
        self.log_view.appendPlainText(f"[{stamp}] {prefix} {text}")

    # ------------------------------------------------------------------
    def _schedule_save(self) -> None:
        self._save_timer.start(500)

    def _save_config(self) -> None:
        try:
            self.config.save()
        except OSError as exc:
            self._log_line("error", f"Không lưu được config: {exc}")

    def _refresh_status(self) -> None:
        for camera_id, level in self._levels.items():
            item = self._camera_items.get(camera_id)
            if item is not None:
                item.setForeground(QColor(LEVEL_COLORS.get(level, "#e7eef7")))
        running = sum(1 for worker in self._workers.values() if worker.isRunning())
        self._mqtt_chip.setText(self._bridge.status)
        self._notify_chip.setText(self._notifier.status)
        model_status = "chưa nạp"
        for worker in self._workers.values():
            model_status = worker.model_status
            break
        self._ai_chip.setText(f"AI: {model_status}")
        self.model_note.setText(f"Model AI: {model_status}")
        self.statusBar().showMessage(
            f"{running}/{len(self._workers)} camera đang chạy · "
            f"{self.config.path.name} · ROI lưu tự động",
            4000,
        )

    # ------------------------------------------------------------------
    def closeEvent(self, event) -> None:  # noqa: N802
        for worker in self._workers.values():
            worker.stop()
        self._workers.clear()
        self._bridge.stop()
        self._notifier.stop()
        self._save_config()
        super().closeEvent(event)
