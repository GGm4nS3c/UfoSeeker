"""Construir cada widget de la interfaz, sin red.

Existe por un fallo concreto: `ptz_panel.py` referenciaba una variable local que
había pasado a ser atributo, y la app moría con `NameError` al arrancar. Ningún
test tocaba ese constructor, así que el suite seguía en verde. Un `__init__` que
no se ejecuta nunca en las pruebas es un `__init__` sin probar.
"""

from __future__ import annotations

import pytest

from ufocam.camera.onvif_client import AsecamOnvif
from ufocam.camera.video_config import VideoConfig
from ufocam.services.ptz import PtzService
from ufocam.ui import discovery_dialog
from ufocam.ui.discovery_dialog import DiscoveryDialog
from ufocam.ui.ptz_panel import PtzPanel
from ufocam.ui.settings_panel import SettingsPanel
from ufocam.video.pipeline import VideoPipeline
from ufocam.video.widget import VideoWidget


@pytest.fixture
def onvif():
    return AsecamOnvif("10.0.0.1")


def test_se_construye_el_panel_ptz(qt_app, onvif):
    panel = PtzPanel(PtzService(onvif, None, "PtzMain"))
    assert panel.speed.value() == 50
    assert panel.backend_label.text()


def test_se_construye_el_panel_de_ajustes(qt_app, onvif):
    panel = SettingsPanel(
        onvif, VideoConfig("10.0.0.1", "admin", "x"), "VideoEncodeMain", "VideoSourceMain"
    )
    assert panel._tabs.count() == 4
    assert panel._interactive


def test_se_construye_el_video(qt_app):
    widget = VideoWidget(VideoPipeline("rtsp://10.0.0.1/stream0"))
    assert widget is not None


def test_se_construye_el_dialogo_de_descubrimiento(qt_app, monkeypatch):
    # `_scan` se lanza desde el constructor; sin esto, cada ejecución del suite
    # soltaría un multicast de 3 s a la LAN real.
    monkeypatch.setattr(discovery_dialog, "run_async", lambda *a, **k: None)
    dialog = DiscoveryDialog()
    assert not dialog.rescan.isEnabled(), "durante la búsqueda el botón se bloquea"


def test_todos_los_botones_tienen_algo_conectado(qt_app, onvif):
    """Un botón sin receptores es un botón muerto en pantalla."""
    from PySide6.QtCore import SIGNAL
    from PySide6.QtWidgets import QAbstractButton

    panel = SettingsPanel(
        onvif, VideoConfig("10.0.0.1", "admin", "x"), "VideoEncodeMain", "VideoSourceMain"
    )
    ptz = PtzPanel(PtzService(onvif, None, "PtzMain"))
    for root in (panel, ptz):
        for button in root.findChildren(QAbstractButton):
            conexiones = sum(
                button.receivers(SIGNAL(firma))
                for firma in ("clicked()", "pressed()", "toggled(bool)")
            )
            assert conexiones > 0, f"{button.text()!r} no hace nada"
