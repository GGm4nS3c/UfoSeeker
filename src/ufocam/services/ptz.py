"""Servicio PTZ: semántica press/release con backend ONVIF y fallback propietario.

Reglas (validadas en hardware, ver investigación §9 y handoff §14):
- press → un ContinuousMove; la cámara sigue sola (no reenviar en hold).
- release → un Stop. Stop de emergencia en pérdida de foco/cierre.
- Un solo worker serializa comando→stop y evita carreras.
- Pan/tilt/zoom: ONVIF primero; si falla una operación se conmuta a
  /setPTZCmd y se informa. Focus: propietario directo (ONVIF sin validar).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from enum import Enum, auto

from PySide6.QtCore import QObject, Signal

from ufocam.camera import proprietary as prop
from ufocam.camera.onvif_client import AsecamOnvif
from ufocam.camera.proprietary import ProprietaryPtz


class PtzAction(Enum):
    UP = auto()
    DOWN = auto()
    LEFT = auto()
    RIGHT = auto()
    ZOOM_IN = auto()
    ZOOM_OUT = auto()
    FOCUS_FAR = auto()
    FOCUS_NEAR = auto()


_ONVIF_VECTORS = {
    PtzAction.UP: (0.0, 1.0, 0.0),
    PtzAction.DOWN: (0.0, -1.0, 0.0),
    PtzAction.LEFT: (-1.0, 0.0, 0.0),
    PtzAction.RIGHT: (1.0, 0.0, 0.0),
    PtzAction.ZOOM_IN: (0.0, 0.0, 1.0),
    PtzAction.ZOOM_OUT: (0.0, 0.0, -1.0),
}

_PROPRIETARY_CMDS = {
    PtzAction.UP: prop.CMD_UP,
    PtzAction.DOWN: prop.CMD_DOWN,
    PtzAction.LEFT: prop.CMD_LEFT,
    PtzAction.RIGHT: prop.CMD_RIGHT,
    PtzAction.ZOOM_IN: prop.CMD_ZOOM_TELE,
    PtzAction.ZOOM_OUT: prop.CMD_ZOOM_WIDE,
    PtzAction.FOCUS_FAR: prop.CMD_FOCUS_FAR,
    PtzAction.FOCUS_NEAR: prop.CMD_FOCUS_NEAR,
}

_FOCUS_ACTIONS = {PtzAction.FOCUS_FAR, PtzAction.FOCUS_NEAR}


class PtzService(QObject):
    backend_changed = Signal(str)   # "ONVIF" | "Propietario"
    error = Signal(str)

    def __init__(
        self,
        onvif: AsecamOnvif,
        proprietary_ptz: ProprietaryPtz | None,
        profile_token: str,
        parent=None,
    ):
        super().__init__(parent)
        self._onvif = onvif
        self._prop = proprietary_ptz
        self._profile = profile_token
        self.speed = 0.5            # [0.05..1.0] solo aplica al backend ONVIF
        self._onvif_ok = True       # se degrada al primer fault de movimiento
        self._active: PtzAction | None = None
        self._closed = False
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ptz")

    # ---------- API para la UI (hilo GUI) ----------

    def press(self, action: PtzAction) -> None:
        if self._closed or self._active == action:
            return  # cerrado o auto-repeat
        if self._active is not None:
            self._submit_stop(self._active)
        self._active = action
        self._executor.submit(self._do_move, action)

    def release(self, action: PtzAction) -> None:
        if self._closed or self._active != action:
            return
        self._active = None
        self._submit_stop(action)

    def emergency_stop(self) -> None:
        if self._closed:
            return
        active, self._active = self._active, None
        # stop en ambos backends, best-effort
        self._executor.submit(self._do_stop, active or PtzAction.UP, both=True)

    def shutdown(self) -> None:
        if self._closed:
            return
        self.emergency_stop()
        self._closed = True
        self._executor.shutdown(wait=False)

    # ---------- workers ----------

    def _submit_stop(self, action: PtzAction) -> None:
        self._executor.submit(self._do_stop, action)

    def _do_move(self, action: PtzAction) -> None:
        if action in _FOCUS_ACTIONS or not self._onvif_ok:
            self._prop_send(action)
            return
        try:
            pan, tilt, zoom = _ONVIF_VECTORS[action]
            s = self.speed
            self._onvif.ptz_move(self._profile, pan * s, tilt * s, zoom * s)
        except Exception as exc:
            self._degrade(f"ONVIF ContinuousMove falló: {exc}")
            self._prop_send(action)

    def _do_stop(self, action: PtzAction, both: bool = False) -> None:
        onvif_needed = both or (action not in _FOCUS_ACTIONS and self._onvif_ok)
        prop_needed = both or (action in _FOCUS_ACTIONS) or not self._onvif_ok
        if onvif_needed:
            try:
                self._onvif.ptz_stop(self._profile)
            except Exception as exc:
                self._degrade(f"ONVIF Stop falló: {exc}")
                prop_needed = True
        if prop_needed and self._prop is not None:
            try:
                self._prop.stop()
            except Exception as exc:
                self.error.emit(f"Stop propietario falló: {exc}")

    def _prop_send(self, action: PtzAction) -> None:
        if self._prop is None:
            self.error.emit("Sin backend propietario configurado (tokens SOAP)")
            return
        try:
            self._prop.send(_PROPRIETARY_CMDS[action])
        except Exception as exc:
            self.error.emit(f"Backend propietario falló: {exc}")

    def _degrade(self, reason: str) -> None:
        if self._onvif_ok:
            self._onvif_ok = False
            self.error.emit(reason)
            self.backend_changed.emit("Propietario")
