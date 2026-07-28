"""Ventana principal: video + PTZ + ajustes, con conexión perezosa a la cámara.

Todo el tráfico de red va en hilos de trabajo; el hilo GUI solo pinta.
"""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QImage
from PySide6.QtWidgets import (
    QDockWidget,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ufocam.camera.auth import soap_token
from ufocam.camera.onvif_client import AsecamOnvif
from ufocam.camera.proprietary import ProprietaryPtz
from ufocam.camera.video_config import VideoConfig
from ufocam.config import CameraSettings
from ufocam.services.ptz import PtzService
from ufocam.services.worker import run_async
from ufocam.ui.discovery_dialog import DiscoveryDialog
from ufocam.ui.ptz_panel import PtzPanel
from ufocam.ui.settings_panel import SettingsPanel
from ufocam.video.pipeline import VideoPipeline
from ufocam.video.widget import VideoWidget

_DARK_STYLE = """
QMainWindow, QWidget { background: #0a0f0c; color: #c8ffe0; font-size: 13px; }

QGroupBox {
    border: 1px solid #234d38; border-radius: 8px;
    margin-top: 12px; padding: 12px 8px 8px 8px;
    background: #0e1611;
}
QGroupBox::title {
    color: #50ffaa; font-weight: bold; letter-spacing: 1px;
    subcontrol-origin: margin; left: 10px; padding: 0 4px;
}

QPushButton {
    background: #142a1e; color: #d8ffe9;
    border: 1px solid #2f6a4c; border-radius: 6px;
    padding: 9px 12px; font-weight: bold;
}
QPushButton:hover { background: #1c3c2a; border-color: #50ffaa; }
QPushButton:pressed { background: #50ffaa; color: #06120c; }
QPushButton:disabled { color: #4a7a61; border-color: #1c3a2a; background: #0e1a13; }

QPushButton#arrowBtn { font-size: 20px; min-width: 52px; min-height: 40px; }
QPushButton#stopBtn {
    background: #3a120c; color: #ff7a5c; border: 2px solid #b03a24;
    min-height: 40px; font-size: 14px;
}
QPushButton#stopBtn:hover { background: #55190f; border-color: #ff6040; }
QPushButton#stopBtn:pressed { background: #ff6040; color: #1a0300; }
QPushButton#captureBtn {
    background: #0f2a3a; color: #6cd8ff; border: 2px solid #2a7ba0;
    min-height: 44px; font-size: 15px; letter-spacing: 2px;
}
QPushButton#captureBtn:hover { background: #164058; border-color: #6cd8ff; }
QPushButton#captureBtn:pressed { background: #6cd8ff; color: #04121c; }

QComboBox, QSpinBox, QLineEdit {
    background: #142a1e; border: 1px solid #2f6a4c; border-radius: 5px;
    padding: 6px; selection-background-color: #2f6a4c;
}
QComboBox:hover, QSpinBox:hover { border-color: #50ffaa; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow {
    image: none; border-left: 5px solid transparent;
    border-right: 5px solid transparent; border-top: 6px solid #50ffaa;
}
QComboBox QAbstractItemView {
    background: #0e1611; border: 1px solid #2f6a4c;
    selection-background-color: #1c3c2a;
}

QSlider::groove:horizontal { background: #234d38; height: 6px; border-radius: 3px; }
QSlider::handle:horizontal {
    background: #50ffaa; width: 18px; height: 18px;
    margin: -6px 0; border-radius: 9px;
}
QSlider::sub-page:horizontal { background: #2f8a5e; border-radius: 3px; }

QLabel#legendLabel { color: #5da983; font-size: 11px; padding-top: 4px; }
QStatusBar { color: #50ffaa; border-top: 1px solid #234d38; }
QMenuBar { background: #0e1611; }
QMenuBar::item:selected { background: #1c3c2a; }
QMenu { background: #0e1611; border: 1px solid #2f6a4c; }
QMenu::item:selected { background: #1c3c2a; }
QDockWidget::title { background: #0e1611; padding: 6px; font-weight: bold; }
QToolTip { background: #0e1611; color: #c8ffe0; border: 1px solid #50ffaa; }
QScrollBar:vertical { background: #0e1611; width: 10px; }
QScrollBar::handle:vertical { background: #2f6a4c; border-radius: 5px; min-height: 24px; }
"""


class _PipelineBridge(QObject):
    """Puente hilo-seguro: el pipeline emite desde su hilo, la GUI recibe encolado."""

    event = Signal(str, str)


class MainWindow(QMainWindow):
    def __init__(self, settings: CameraSettings):
        super().__init__()
        self.settings = settings
        self.setWindowTitle("ufocam — Asecam sky watch")
        self.setStyleSheet(_DARK_STYLE)
        self.resize(1280, 760)

        self.onvif = AsecamOnvif(settings.host, settings.onvif_port)
        self.video_config = self._build_video_config()
        self.proprietary = self._build_proprietary()
        self.ptz_service = PtzService(self.onvif, self.proprietary, "MainStream", self)
        self._bridge = _PipelineBridge(self)
        self._bridge.event.connect(self._on_pipeline_event)
        self.pipeline = VideoPipeline(
            settings.rtsp_url("/stream0"),
            settings.rtsp_transport,
            on_event=self._bridge.event.emit,
        )

        self.video = VideoWidget(self.pipeline)
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.video)
        self.setCentralWidget(central)

        self.ptz_panel = PtzPanel(self.ptz_service)
        self.settings_panel = SettingsPanel(
            self.onvif, self.video_config, "VideoEncodeMain", "VideoSourceMain"
        )
        self.capture_btn = QPushButton("📷  CAPTURA  (S)")
        capture_btn = self.capture_btn
        capture_btn.setObjectName("captureBtn")
        capture_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        capture_btn.clicked.connect(self._snapshot)
        side = QWidget()
        side_lay = QVBoxLayout(side)
        side_lay.addWidget(capture_btn)
        side_lay.addWidget(self.ptz_panel)
        side_lay.addWidget(self.settings_panel)
        scroll = QScrollArea()
        scroll.setWidget(side)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        dock = QDockWidget("Control", self)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable)
        dock.setWidget(scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

        self.backend_label = QLabel("ONVIF")
        self.statusBar().addPermanentWidget(QLabel("backend:"))
        self.statusBar().addPermanentWidget(self.backend_label)
        self.statusBar().showMessage(
            f"Cámara: {settings.rtsp_url_redacted('/stream0')}"
        )

        menu = self.menuBar().addMenu("Cámara")
        discover_action = QAction("🔍 Descubrir…", self)
        discover_action.triggered.connect(self._discover)
        menu.addAction(discover_action)
        capture_action = QAction("📷 Captura", self)
        capture_action.setShortcut("S")
        capture_action.triggered.connect(self._snapshot)
        menu.addAction(capture_action)

        # señales
        self.ptz_service.backend_changed.connect(self.backend_label.setText)
        self.ptz_service.error.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.settings_panel.status.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.settings_panel.applied.connect(self._on_config_applied)

        self.pipeline.start()
        self.settings_panel.load_from_camera()
        self._load_device_info()
        self._check_credentials()

    # ---------- helpers ----------

    def _check_credentials(self) -> None:
        """El fallo más común: .env con la contraseña de plantilla. El PTZ
        funcionaría igual (ONVIF sin auth en esta cámara) pero RTSP da 401,
        así que hay que gritarlo bien claro."""
        if self.settings.password in ("", "change-me"):
            msg = "⚠ ASECAM_PASSWORD sin configurar en .env — el video dará 401"
            self.video.status_line = msg
            self.statusBar().showMessage(msg)
            self.show_error(
                "La contraseña RTSP no está configurada.\n\n"
                "Edita el archivo .env (junto a pyproject.toml) y cambia\n"
                "ASECAM_PASSWORD=change-me por la contraseña real de la cámara.\n\n"
                "El PTZ puede funcionar igualmente porque esta cámara acepta\n"
                "ONVIF sin autenticación, pero el video RTSP la exige."
            )

    def _on_pipeline_event(self, kind: str, detail: str) -> None:
        if kind == "connected":
            self.statusBar().showMessage(f"Video conectado: {detail}", 8000)
            self.video.status_line = ""
        elif kind == "error":
            self.statusBar().showMessage(detail, 15000)
        elif kind == "reconnecting":
            self.statusBar().showMessage(f"Reintentando video {detail}…", 5000)

    def _build_proprietary(self) -> ProprietaryPtz | None:
        """Backend propietario: única vía del focus, así que nunca debe faltar.

        Los tokens se derivan de usuario/contraseña (DES-ECB "WebLogin"); las
        variables de entorno solo sirven para forzarlos a mano si otro firmware
        cambiara el esquema.
        """
        import os

        userid = os.environ.get("ASECAM_SOAP_USERID") or soap_token(self.settings.user)
        passwd = os.environ.get("ASECAM_SOAP_PASSWD") or soap_token(self.settings.password)
        if not (userid and passwd):
            return None
        return ProprietaryPtz(
            self.settings.host, self.settings.user, self.settings.password, userid, passwd
        )

    def _build_video_config(self) -> VideoConfig:
        """Cliente del API propietario de vídeo: la única vía a casi todos los ajustes."""
        return VideoConfig(self.settings.host, self.settings.user, self.settings.password)

    def _load_device_info(self) -> None:
        run_async(
            self.onvif.device_information,
            lambda info: self.setWindowTitle(
                f"ufocam — {info.get('Model') or 'cámara'} @ {self.settings.host}"
            ),
            lambda e: self.statusBar().showMessage(f"Sin datos de dispositivo: {e}", 8000),
        )

    def _on_config_applied(self, applied, warnings: list[str]) -> None:
        msg = f"Aplicado: {applied.codec} {applied.width}x{applied.height}@{applied.fps_limit} GOP {applied.gov_length}"
        if warnings:
            msg += "  ⚠ " + "; ".join(warnings)
        self.statusBar().showMessage(msg, 12000)
        if not applied.restart_video:
            # Brillo, ruido, QP y demás se aplican en caliente: reconectar por
            # ellos solo regalaría un parpadeo de varios segundos.
            return
        self.video.status_line = "⚙ la cámara está reiniciando el video…"
        # la cámara tarda 2-4 s en reiniciar su encoder: reconectar tras el
        # reinicio y verificar después que el stream trae la config nueva
        self._pending_cfg = applied
        QTimer.singleShot(2500, self.pipeline.restart)
        QTimer.singleShot(10000, self._verify_applied)

    def _verify_applied(self) -> None:
        cfg = getattr(self, "_pending_cfg", None)
        if cfg is None or not (cfg.width and cfg.height):
            self._pending_cfg = None
            return   # resolución con alias ("1080P"): no hay nada que comparar
        self._pending_cfg = None
        st = self.pipeline.stats
        if st.connected and (st.width, st.height) != (cfg.width, cfg.height):
            # reconectó antes de que la cámara aplicara: un reintento más
            self.statusBar().showMessage("El stream traía la config vieja — reconectando…", 6000)
            self.pipeline.restart()

    # ---------- captura ----------

    def _snapshot(self) -> None:
        # Dos capturas dentro del mismo segundo comparten nombre de archivo
        # (el sello es ...%H%M%S) y la segunda pisaba a la primera en silencio.
        if getattr(self, "_snapshot_busy", False):
            return
        frame = self.pipeline.latest()
        if frame is None:
            self.statusBar().showMessage("📷 Sin frame que capturar (video desconectado)", 6000)
            return
        rgb = frame.rgb.copy()
        self._snapshot_busy = True
        self.capture_btn.setEnabled(False)

        def work():
            h, w, _ = rgb.shape
            img = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888)
            base = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.PicturesLocation
            ) or str(Path.home())
            out_dir = Path(base) / "ufocam"
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / time.strftime("ufocam_%Y%m%d_%H%M%S.png")
            if not img.save(str(path)):
                raise RuntimeError(f"no se pudo escribir {path}")
            return path

        def done(message: str) -> None:
            self._snapshot_busy = False
            self.capture_btn.setEnabled(True)
            self.statusBar().showMessage(message, 12000)

        run_async(
            work,
            lambda p: done(f"📷 Captura guardada: {p}"),
            lambda e: done(f"Error al capturar: {e.splitlines()[-1]}"),
        )

    def _discover(self) -> None:
        dlg = DiscoveryDialog(self)
        if dlg.exec() and dlg.selected_host:
            host = dlg.selected_host
            self.settings.host = host
            self.onvif = AsecamOnvif(host, self.settings.onvif_port)
            self.video_config = self._build_video_config()
            self.proprietary = self._build_proprietary()
            self.ptz_service.shutdown()
            self.ptz_service = PtzService(self.onvif, self.proprietary, "MainStream", self)
            self.ptz_service.backend_changed.connect(self.backend_label.setText)
            self.ptz_service.error.connect(lambda m: self.statusBar().showMessage(m, 8000))
            # Reapuntar los paneles, no solo los atributos de la ventana: si no,
            # el vídeo pasaba a la cámara nueva mientras los botones PTZ hablaban
            # con el servicio ya cerrado y los ajustes se escribían en la vieja.
            self.ptz_panel.set_service(self.ptz_service)
            self.settings_panel.set_camera(self.onvif, self.video_config)
            self.pipeline.restart(self.settings.rtsp_url("/stream0"))
            self._load_device_info()

    # ---------- teclado y ciclo de vida ----------

    def keyPressEvent(self, event) -> None:
        if not self.ptz_panel.handle_key(event, pressed=True):
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if not self.ptz_panel.handle_key(event, pressed=False):
            super().keyReleaseEvent(event)

    def changeEvent(self, event) -> None:
        # perder el foco de la app = stop de seguridad (regla del handoff)
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow():
            self.ptz_service.emergency_stop()
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        self.ptz_service.shutdown()
        # Timeout corto: el lector puede estar atascado hasta 6 s dentro de
        # decode() y la ventana se quedaba pintada en pantalla mientras tanto.
        # El hilo es daemon, así que se lo lleva el proceso al salir.
        self.pipeline.stop(timeout=1.0)
        super().closeEvent(event)

    def show_error(self, message: str) -> None:
        QMessageBox.warning(self, "ufocam", message)
