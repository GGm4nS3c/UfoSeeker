"""Qt sin pantalla para todo el suite.

`QT_QPA_PLATFORM` tiene que estar puesto antes de que *cualquier* módulo importe
PySide6, y el orden de importación entre archivos de test no está garantizado.
Aquí es el único sitio donde eso se cumple siempre.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="session")
def qt_app():
    """Una sola QApplication para toda la sesión: crear dos aborta el proceso."""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
