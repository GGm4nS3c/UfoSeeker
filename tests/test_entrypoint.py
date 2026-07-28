"""El arranque elige backend de Qt antes de importar PySide6.

Existe por un fallo concreto: bajo WSLg, Qt escoge Wayland y ahí no puede crear
desplegables con captura de ratón. Los `QComboBox` aparecían sueltos por el
escritorio, no se cerraban y hacían falta varios clics para elegir una opción.
"""

from __future__ import annotations

import pytest

from ufocam.__main__ import force_x11_on_wsl

WSLG = {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0", "WSL_DISTRO_NAME": "kali-linux"}


def test_en_wslg_se_fuerza_xcb():
    env = dict(WSLG)
    assert force_x11_on_wsl(env) == "xcb"
    assert env["QT_QPA_PLATFORM"] == "xcb"


@pytest.mark.parametrize(
    "quitar, motivo",
    [
        ("WAYLAND_DISPLAY", "sin Wayland no hay nada que evitar"),
        ("DISPLAY", "sin servidor X no hay a dónde caer"),
        ("WSL_DISTRO_NAME", "en Wayland nativo los desplegables funcionan"),
    ],
)
def test_no_se_toca_fuera_de_wslg(quitar, motivo, monkeypatch):
    monkeypatch.setattr("ufocam.__main__._is_wsl", lambda: False)
    env = {k: v for k, v in WSLG.items() if k != quitar}
    assert force_x11_on_wsl(env) is None, motivo
    assert "QT_QPA_PLATFORM" not in env


def test_una_eleccion_explicita_manda():
    """Sin esto, el suite se saldría de `offscreen` y abriría ventanas de verdad."""
    env = dict(WSLG, QT_QPA_PLATFORM="offscreen")
    assert force_x11_on_wsl(env) is None
    assert env["QT_QPA_PLATFORM"] == "offscreen"
