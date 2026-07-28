"""Widget de video con HUD estilo ufohunt (crosshair, brackets, telemetría).

Repinta tirando del buzón del pipeline con un QTimer: si llegan frames más
rápido de lo que pintamos, se descartan solos (nunca se acumula latencia).
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ufocam.video.pipeline import VideoPipeline

HUD_COLOR = QColor(80, 255, 170)          # verde fósforo
HUD_DIM = QColor(80, 255, 170, 110)
HUD_ALERT = QColor(255, 96, 64)


class VideoWidget(QWidget):
    def __init__(self, pipeline: VideoPipeline, parent=None):
        super().__init__(parent)
        self.pipeline = pipeline
        self.hud_enabled = True
        self.status_line = ""
        self._image: QImage | None = None
        self._frame_age_ms = 0.0
        self.setMinimumSize(640, 360)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._pull_frame)
        self._timer.start(8)  # ~120 Hz de sondeo; pinta solo si hay frame nuevo

    def _pull_frame(self) -> None:
        frame = self.pipeline.latest()
        if frame is None:
            if self._image is not None or self.status_line:
                self.update()
            return
        self._frame_age_ms = (time.monotonic() - frame.arrived_monotonic) * 1000
        rgb = frame.rgb
        h, w, _ = rgb.shape
        # QImage referencia la memoria numpy; copy() la independiza del buzón
        self._image = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(6, 10, 8))
        target = self.rect()
        if self._image is not None:
            scaled = self._image.scaled(
                target.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (target.width() - scaled.width()) // 2
            y = (target.height() - scaled.height()) // 2
            p.drawImage(x, y, scaled)
        if self.hud_enabled:
            self._paint_hud(p)
        p.end()

    def _paint_hud(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        cx, cy = w // 2, h // 2
        stats = self.pipeline.stats

        pen = QPen(HUD_DIM, 1)
        p.setPen(pen)
        # crosshair central con hueco
        gap, arm = 14, 46
        p.drawLine(cx - arm, cy, cx - gap, cy)
        p.drawLine(cx + gap, cy, cx + arm, cy)
        p.drawLine(cx, cy - arm, cx, cy - gap)
        p.drawLine(cx, cy + gap, cx, cy + arm)
        p.drawEllipse(cx - 90, cy - 90, 180, 180)

        # brackets de esquina
        m, L = 12, 34
        for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            x0 = m if sx > 0 else w - m
            y0 = m if sy > 0 else h - m
            p.drawLine(x0, y0, x0 + sx * L, y0)
            p.drawLine(x0, y0, x0, y0 + sy * L)

        p.setFont(QFont("Monospace", 9))
        if stats.connected:
            p.setPen(QPen(HUD_COLOR, 1))
            lines = [
                "● LIVE",
                f"{stats.codec.upper()} {stats.width}x{stats.height}",
                f"{stats.fps:.1f} FPS  Δ{stats.frame_interval_ms:.0f}ms",
                f"{stats.transport.upper()}  edad {self._frame_age_ms:.0f}ms",
            ]
        else:
            p.setPen(QPen(HUD_ALERT, 1))
            detail = stats.last_error or "conectando..."
            # partir mensajes largos para que quepan en pantalla
            wrapped = [detail[i:i + 52] for i in range(0, len(detail), 52)][:3]
            lines = ["○ SIN SEÑAL", *wrapped]
        for i, line in enumerate(lines):
            p.drawText(m + 10, m + 26 + i * 15, line)

        if self.status_line:
            p.setPen(QPen(HUD_COLOR, 1))
            p.drawText(m + 10, h - m - 10, self.status_line)
