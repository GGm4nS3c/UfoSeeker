"""Panel PTZ: botones mantener-presionado + atajos de teclado.

Teclas (como el script validado del handoff): flechas = pan/tilt,
+/- = zoom, / = focus lejos, * = focus cerca, Espacio = STOP.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
)

from ufocam.services.ptz import PtzAction, PtzService

_KEYMAP = {
    Qt.Key.Key_Up: PtzAction.UP,
    Qt.Key.Key_Down: PtzAction.DOWN,
    Qt.Key.Key_Left: PtzAction.LEFT,
    Qt.Key.Key_Right: PtzAction.RIGHT,
    Qt.Key.Key_Plus: PtzAction.ZOOM_IN,
    Qt.Key.Key_Minus: PtzAction.ZOOM_OUT,
    Qt.Key.Key_Slash: PtzAction.FOCUS_FAR,
    Qt.Key.Key_Asterisk: PtzAction.FOCUS_NEAR,
    # RePág/AvPág: foco sin depender de teclas con Shift en teclado español
    Qt.Key.Key_PageUp: PtzAction.FOCUS_NEAR,
    Qt.Key.Key_PageDown: PtzAction.FOCUS_FAR,
}


class HoldButton(QPushButton):
    """Botón que emite acción al presionar y stop al soltar o salir el cursor.

    El servicio se pide al panel en el momento de la pulsación en vez de guardarlo:
    al cambiar de cámara se crea un `PtzService` nuevo y el viejo queda cerrado, y
    cualquier referencia capturada en un lambda dejaría el botón mudo para siempre
    sin dar ningún error.
    """

    def __init__(self, text: str, action: PtzAction, panel: PtzPanel):
        super().__init__(text)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # el teclado lo maneja la ventana
        self._action = action
        self._panel = panel
        self._held = False
        self.pressed.connect(self._on_pressed)
        self.released.connect(self._on_released)

    def _on_pressed(self) -> None:
        self._held = True
        self._panel.service.press(self._action)

    def _on_released(self) -> None:
        if self._held:
            self._held = False
            self._panel.service.release(self._action)

    def leaveEvent(self, event) -> None:
        # Solo suelta si este botón estaba pulsado: si no, pasar el ratón por
        # encima cortaba el movimiento que se había iniciado con el teclado.
        self._on_released()
        super().leaveEvent(event)


class PtzPanel(QGroupBox):
    def __init__(self, service: PtzService, parent=None):
        super().__init__("PTZ", parent)
        self.service = service

        grid = QGridLayout()
        grid.setSpacing(6)
        arrows = {
            (0, 1): ("▲", PtzAction.UP),
            (1, 0): ("◀", PtzAction.LEFT),
            (1, 2): ("▶", PtzAction.RIGHT),
            (2, 1): ("▼", PtzAction.DOWN),
        }
        for (row, col), (text, action) in arrows.items():
            btn = HoldButton(text, action, self)
            btn.setObjectName("arrowBtn")
            grid.addWidget(btn, row, col)
        stop = QPushButton("⏹ STOP")
        stop.setObjectName("stopBtn")
        stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        stop.clicked.connect(lambda: self.service.emergency_stop())
        grid.addWidget(stop, 1, 1)

        zoom_in = HoldButton("🔎 Zoom +", PtzAction.ZOOM_IN, self)
        zoom_out = HoldButton("🔎 Zoom −", PtzAction.ZOOM_OUT, self)
        focus_near = HoldButton("🎯 Foco + (cerca)", PtzAction.FOCUS_NEAR, self)
        focus_far = HoldButton("🎯 Foco − (lejos)", PtzAction.FOCUS_FAR, self)
        focus_near.setToolTip("Acercar el plano de enfoque — tecla * o RePág")
        focus_far.setToolTip("Alejar el plano de enfoque — tecla / o AvPág")
        grid.addWidget(zoom_in, 3, 0)
        grid.addWidget(zoom_out, 3, 2)
        grid.addWidget(focus_near, 4, 0)
        grid.addWidget(focus_far, 4, 2)

        speed_label = QLabel("Velocidad ONVIF: 50%")
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(5, 100)
        self.speed.setValue(50)
        self.speed.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        def _on_speed(v: int) -> None:
            self.service.speed = v / 100.0
            speed_label.setText(f"Velocidad ONVIF: {v}%")

        self.speed.valueChanged.connect(_on_speed)

        self.backend_label = QLabel("Backend: ONVIF")
        self._connect_backend_label(service)

        legend = QLabel(
            "⌨ Flechas: mover · +/−: zoom · RePág/AvPág (o * y /): foco\n"
            "Espacio: STOP · S: captura · Mantener presionado = mover"
        )
        legend.setObjectName("legendLabel")
        legend.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addWidget(speed_label)
        layout.addWidget(self.speed)
        layout.addWidget(self.backend_label)
        layout.addWidget(legend)

    # --- cambio de cámara ---

    def _connect_backend_label(self, service: PtzService) -> None:
        service.backend_changed.connect(self._on_backend_changed)

    def _on_backend_changed(self, name: str) -> None:
        self.backend_label.setText(f"Backend: {name}")

    def set_service(self, service: PtzService) -> None:
        """Reapunta el panel entero a otro servicio PTZ.

        Los botones ya leen `self.service` en cada pulsación, así que aquí solo
        queda mover la etiqueta de backend y reaplicar la velocidad: el servicio
        nuevo nace a 0.5 y el slider seguiría marcando otra cosa.
        """
        if service is self.service:
            return
        try:
            self.service.backend_changed.disconnect(self._on_backend_changed)
        except (RuntimeError, TypeError):
            pass   # ya estaba desconectado o el objeto C++ se fue: da igual
        self.service = service
        self._connect_backend_label(service)
        service.speed = self.speed.value() / 100.0
        self.backend_label.setText("Backend: —")

    # --- teclado: lo llama la ventana principal ---

    def handle_key(self, event, pressed: bool) -> bool:
        if event.isAutoRepeat():
            return event.key() in _KEYMAP or event.text() in "+-/*"
        action = _KEYMAP.get(event.key())
        if action is None and event.text() in ("+", "-", "/", "*"):
            action = {
                "+": PtzAction.ZOOM_IN, "-": PtzAction.ZOOM_OUT,
                "/": PtzAction.FOCUS_FAR, "*": PtzAction.FOCUS_NEAR,
            }[event.text()]
        if action is None:
            if pressed and event.key() == Qt.Key.Key_Space:
                self.service.emergency_stop()
                return True
            return False
        if pressed:
            self.service.press(action)
        else:
            self.service.release(action)
        return True
