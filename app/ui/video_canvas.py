"""Khung video tương tác: vẽ khung xương, vùng ROI đa giác, trạng thái."""

from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..config import CameraConfig
from ..core.types import KP_CONF_MIN, SKELETON_EDGES, Track
from .theme import LEVEL_COLORS

ZONE_STYLES: dict[str, tuple[str, str]] = {
    "danger_zone": ("#ff5d5d", "Vùng nguy hiểm"),
    "drying_zone": ("#ffd166", "Vùng giàn phơi"),
    "medicine_zone": ("#63e6be", "Vùng bàn thuốc"),
}

TRACK_COLORS: dict[str, str] = {
    "child": "#4dd0e1",
    "adult": "#90caf9",
    "elderly": "#ce93d8",
    "clothes_hanging": "#ffd166",
    "medicine_box": "#f5f5f5",
    "cup": "#a5d6a7",
}


class VideoCanvas(QWidget):
    """Một ô hiển thị camera, hỗ trợ chỉnh vùng đa giác bằng chuột."""

    polygon_committed = Signal(str, str, list)  # camera_id, zone_key, points

    def __init__(self, camera: CameraConfig, parent=None) -> None:
        super().__init__(parent)
        self.camera = camera
        self._image: QImage | None = None
        self._packet = None
        self._status = "Đang kết nối nguồn…"
        self._level = "ok"
        self._edit_mode = False
        self._draft: list[list[float]] = []
        self.setMinimumSize(300, 190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)

    # ------------------------------------------------------------------
    def set_packet(self, packet) -> None:
        self._packet = packet
        self._status = packet.status_text or self._status
        self._level = packet.level or "ok"
        if packet.image is not None:
            height, width = packet.image.shape[:2]
            self._image = QImage(
                packet.image.data,
                width,
                height,
                int(packet.image.strides[0]),
                QImage.Format_RGB888,
            ).copy()
        self.update()

    def set_edit_mode(self, enabled: bool) -> None:
        self._edit_mode = enabled
        if not enabled:
            self._draft = []
        self.setCursor(Qt.CrossCursor if enabled else Qt.ArrowCursor)
        self.update()

    @property
    def edit_mode(self) -> bool:
        return self._edit_mode

    def clear_draft(self) -> None:
        self._draft = []
        self.update()

    def apply_zone(self, points: list[list[float]]) -> None:
        self.camera.set_zone(points)
        self.update()

    # ------------------------------------------------------------------
    def _image_rect(self) -> QRectF:
        if self._image is None:
            return QRectF(self.rect())
        available = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        if available.width() <= 0 or available.height() <= 0:
            return QRectF(self.rect())
        scale = min(
            available.width() / self._image.width(),
            available.height() / self._image.height(),
        )
        width = self._image.width() * scale
        height = self._image.height() * scale
        return QRectF(
            available.x() + (available.width() - width) / 2,
            available.y() + (available.height() - height) / 2,
            width,
            height,
        )

    def _to_widget(self, norm_point: Iterable[float], rect: QRectF) -> QPointF:
        x, y = norm_point
        return QPointF(rect.x() + float(x) * rect.width(), rect.y() + float(y) * rect.height())

    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#080c10"))

        rect = self._image_rect()
        if self._image is not None:
            painter.drawImage(rect, self._image)
        else:
            painter.setPen(QColor("#5a6b7d"))
            painter.setFont(QFont("Segoe UI", 11))
            painter.drawText(self.rect(), Qt.AlignCenter, "Chưa có khung hình")

        painter.save()
        painter.setClipRect(rect)
        self._paint_zone(painter, rect)
        if self._packet is not None and self._image is not None:
            self._paint_tracks(painter, rect, self._packet.tracks)
            self._paint_highlights(painter, rect, self._packet.highlights)
        if self._edit_mode:
            self._paint_draft(painter, rect)
        painter.restore()
        self._paint_badge(painter)
        painter.end()

    # ------------------------------------------------------------------
    def _paint_zone(self, painter: QPainter, rect: QRectF) -> None:
        color_hex, label = ZONE_STYLES.get(
            self.camera.zone_key, ("#35d0ba", "Vùng ROI")
        )
        points = self.camera.zone()
        if len(points) < 3:
            return
        polygon = QPolygonF([self._to_widget(p, rect) for p in points])
        color = QColor(color_hex)
        fill = QColor(color)
        fill.setAlpha(38)
        painter.setBrush(QBrush(fill))
        pen = QPen(color, 2, Qt.DashLine)
        painter.setPen(pen)
        painter.drawPolygon(polygon)

        anchor = self._to_widget(points[0], rect)
        painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
        text_rect = QRectF(anchor.x() + 6, anchor.y() + 6, 150, 18)
        painter.setPen(QPen(color))
        painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter, label)

    def _paint_tracks(
        self, painter: QPainter, rect: QRectF, tracks: list[Track]
    ) -> None:
        if not tracks:
            return
        image_w = max(1, self._image.width() if self._image else 1)
        scale = rect.width() / image_w
        show_text = rect.width() >= 260
        font = QFont("Segoe UI", 8, QFont.Bold)
        painter.setFont(font)

        for track in tracks:
            color = QColor(TRACK_COLORS.get(track.label, "#b0bec5"))
            x1, y1, x2, y2 = track.box
            box_rect = QRectF(
                rect.x() + x1 * scale,
                rect.y() + y1 * scale,
                max(2.0, (x2 - x1) * scale),
                max(2.0, (y2 - y1) * scale),
            )
            painter.setPen(QPen(color, 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(box_rect)

            if show_text:
                caption = f"{track.label} #{track.track_id}"
                painter.fillRect(
                    QRectF(box_rect.x(), box_rect.y() - 17, 12 + 7 * len(caption), 17),
                    QColor(8, 12, 16, 190),
                )
                painter.setPen(QPen(color))
                painter.drawText(
                    QRectF(box_rect.x() + 4, box_rect.y() - 17, 200, 17),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    caption,
                )

            keypoints = track.keypoints
            if keypoints is None:
                continue
            confidence = track.kp_conf
            painter.setPen(QPen(color, 2))
            for start, end in SKELETON_EDGES:
                if confidence is not None and (
                    confidence[start] < KP_CONF_MIN or confidence[end] < KP_CONF_MIN
                ):
                    continue
                p1 = QPointF(rect.x() + keypoints[start][0] * scale, rect.y() + keypoints[start][1] * scale)
                p2 = QPointF(rect.x() + keypoints[end][0] * scale, rect.y() + keypoints[end][1] * scale)
                painter.drawLine(p1, p2)
            painter.setBrush(QBrush(color))
            painter.setPen(Qt.NoPen)
            for index, (kx, ky) in enumerate(keypoints):
                if confidence is not None and confidence[index] < KP_CONF_MIN:
                    continue
                painter.drawEllipse(
                    QPointF(rect.x() + kx * scale, rect.y() + ky * scale), 2.2, 2.2
                )

            # Trọng tâm bàn chân
            foot = track.foot_point
            foot_point = QPointF(rect.x() + foot[0] * scale, rect.y() + foot[1] * scale)
            painter.setBrush(QBrush(QColor("#ffe066")))
            painter.setPen(QPen(QColor("#1a1a1a"), 1))
            painter.drawEllipse(foot_point, 4.5, 4.5)

    def _paint_highlights(self, painter: QPainter, rect: QRectF, highlights) -> None:
        if not highlights:
            return
        image_w = max(1, self._image.width() if self._image else 1)
        scale = rect.width() / image_w
        for item in highlights:
            color = QColor(item.color)
            if item.kind == "circle" and item.points:
                center = QPointF(
                    rect.x() + item.points[0][0] * scale,
                    rect.y() + item.points[0][1] * scale,
                )
                radius = max(3.0, item.radius_px * scale)
                pen = QPen(color, 1.5, Qt.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(center, radius, radius)
            elif item.kind == "line" and len(item.points) >= 2:
                p1 = QPointF(rect.x() + item.points[0][0] * scale, rect.y() + item.points[0][1] * scale)
                p2 = QPointF(rect.x() + item.points[1][0] * scale, rect.y() + item.points[1][1] * scale)
                painter.setPen(QPen(color, 1.5, Qt.DotLine))
                painter.drawLine(p1, p2)
                if item.text:
                    midpoint = QPointF((p1.x() + p2.x()) / 2, (p1.y() + p2.y()) / 2)
                    painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                    painter.setPen(QPen(color))
                    painter.drawText(midpoint + QPointF(4, -4), item.text)
            elif item.kind == "label" and item.points:
                pos = QPointF(
                    rect.x() + item.points[0][0] * scale,
                    rect.y() + item.points[0][1] * scale,
                )
                painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
                metrics = painter.fontMetrics()
                width = metrics.horizontalAdvance(item.text) + 14
                path_rect = QRectF(pos.x() - width / 2, pos.y() - 11, width, 22)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(8, 12, 16, 200))
                painter.drawRoundedRect(path_rect, 6, 6)
                painter.setPen(QPen(color))
                painter.drawText(path_rect, Qt.AlignCenter, item.text)

    def _paint_draft(self, painter: QPainter, rect: QRectF) -> None:
        painter.setPen(QPen(QColor("#35d0ba"), 1.5, Qt.DashLine))
        if len(self._draft) >= 2:
            points = [self._to_widget(p, rect) for p in self._draft]
            painter.setBrush(QColor(53, 208, 186, 30))
            painter.drawPolygon(QPolygonF(points))
        painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
        painter.setPen(QPen(QColor("#e7eef7")))
        for index, point in enumerate(self._draft):
            widget_point = self._to_widget(point, rect)
            painter.setBrush(QBrush(QColor("#35d0ba")))
            painter.setPen(QPen(QColor("#04120f"), 1))
            painter.drawEllipse(widget_point, 4.5, 4.5)
            painter.setPen(QPen(QColor("#e7eef7")))
            painter.drawText(widget_point + QPointF(6, -6), str(index + 1))

    def _paint_badge(self, painter: QPainter) -> None:
        color = QColor(LEVEL_COLORS.get(self._level, "#63e6be"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
        text = self._status
        metrics = painter.fontMetrics()
        max_width = max(120, self.width() - 24)
        elided = metrics.elidedText(text, Qt.ElideRight, max_width - 24)
        width = min(max_width, metrics.horizontalAdvance(elided) + 34)
        badge = QRectF(10, self.height() - 36, width, 26)
        path = QPainterPath()
        path.addRoundedRect(badge, 8, 8)
        painter.fillPath(path, QColor(8, 12, 16, 215))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(QPointF(badge.x() + 13, badge.y() + 13), 4, 4)
        painter.setPen(QPen(color))
        painter.drawText(
            QRectF(badge.x() + 23, badge.y(), badge.width() - 28, badge.height()),
            Qt.AlignLeft | Qt.AlignVCenter,
            elided,
        )

        if self._edit_mode:
            painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
            hint = "Chuột trái: thêm đỉnh  •  Chuột phải: khép vùng & lưu  •  Esc: huỷ"
            painter.setPen(QPen(QColor("#9fb3c8")))
            painter.drawText(
                QRectF(12, 10, self.width() - 24, 18),
                Qt.AlignLeft | Qt.AlignVCenter,
                hint,
            )

    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if not self._edit_mode:
            return
        rect = self._image_rect()
        position = event.position()
        if rect.width() <= 0 or rect.height() <= 0:
            return
        if event.button() == Qt.LeftButton:
            if not rect.contains(position):
                return
            self._draft.append(
                [
                    round((position.x() - rect.x()) / rect.width(), 5),
                    round((position.y() - rect.y()) / rect.height(), 5),
                ]
            )
            self.update()
        elif event.button() == Qt.RightButton:
            self._commit_draft()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self._edit_mode and event.button() == Qt.LeftButton:
            self._commit_draft()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if self._edit_mode and event.key() == Qt.Key_Escape:
            self.clear_draft()
            return
        super().keyPressEvent(event)

    def _commit_draft(self) -> None:
        if len(self._draft) >= 3:
            points = [list(p) for p in self._draft]
            self.polygon_committed.emit(self.camera.id, self.camera.zone_key, points)
            self._draft = []
        else:
            self._draft = []
        self.update()
