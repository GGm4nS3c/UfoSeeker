"""Punto de entrada: python -m ufocam (o el script `ufocam` instalado)."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _load_dotenv() -> None:
    """Carga .env del directorio actual sin dependencias (no pisa el entorno)."""
    env_file = Path.cwd() / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def _is_wsl() -> bool:
    if os.environ.get("WSL_DISTRO_NAME"):
        return True
    try:
        return "microsoft" in Path("/proc/sys/kernel/osrelease").read_text().lower()
    except OSError:
        return False


def force_x11_on_wsl(env: dict[str, str] | None = None) -> str | None:
    """Bajo WSLg hay que usar XWayland: en Wayland los desplegables se rompen.

    Para abrir un desplegable, Qt necesita crear un «popup con captura», y Wayland
    solo se lo concede presentando un *serial* de entrada de la ventana con foco.
    Aquí no lo consigue nunca —el cliente no puede activar su propia ventana, y
    además esta app pone `NoFocus` en todos los widgets para que el teclado quede
    libre para el PTZ— así que Qt avisa:

        qt.qpa.wayland: Failed to create grabbing popup.

    y cae a una superficie normal. En Wayland el cliente no puede colocar una
    superficie normal ni recibe el clic de fuera que debería cerrarla: el desplegable
    aparece en cualquier parte del escritorio, no se cierra, y hacen falta varios
    clics para elegir una opción. Con `xcb` el popup se crea con captura y basta uno.

    Solo actúa en WSL, que es donde está comprobado, y nunca pisa una elección
    explícita del usuario (incluido el `offscreen` de las pruebas).
    """
    env = os.environ if env is None else env
    if env.get("QT_QPA_PLATFORM"):
        return None                       # elección explícita: se respeta
    if not env.get("WAYLAND_DISPLAY"):
        return None                       # no es Wayland: no hay nada que evitar
    if not env.get("DISPLAY"):
        return None                       # sin servidor X al que caer
    if not _is_wsl():
        return None                       # Wayland nativo: ahí funciona
    env["QT_QPA_PLATFORM"] = "xcb"
    return "xcb"


def main() -> int:
    _load_dotenv()
    force_x11_on_wsl()   # antes de importar PySide6: después ya no tiene efecto
    from PySide6.QtWidgets import QApplication

    from ufocam.config import CameraSettings
    from ufocam.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("ufocam")
    window = MainWindow(CameraSettings())
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
