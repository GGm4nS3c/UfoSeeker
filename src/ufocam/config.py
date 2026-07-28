"""Configuración por variables de entorno (o .env cargado por el llamador).

Sin secretos hardcodeados: los defaults de laboratorio viven en .env (no
versionado); ver .env.example.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class CameraSettings:
    host: str = field(default_factory=lambda: _env("ASECAM_IP", "192.168.200.152"))
    onvif_port: int = field(default_factory=lambda: int(_env("ASECAM_ONVIF_PORT", "80")))
    rtsp_port: int = field(default_factory=lambda: int(_env("ASECAM_RTSP_PORT", "554")))
    user: str = field(default_factory=lambda: _env("ASECAM_USER", "admin"))
    password: str = field(default_factory=lambda: _env("ASECAM_PASSWORD", ""))
    rtsp_transport: str = field(default_factory=lambda: _env("ASECAM_RTSP_TRANSPORT", "tcp"))

    def rtsp_url(self, path: str = "/stream0") -> str:
        auth = f"{self.user}:{self.password}@" if self.password else ""
        return f"rtsp://{auth}{self.host}:{self.rtsp_port}{path}"

    def rtsp_url_redacted(self, path: str = "/stream0") -> str:
        auth = f"{self.user}:***@" if self.password else ""
        return f"rtsp://{auth}{self.host}:{self.rtsp_port}{path}"
