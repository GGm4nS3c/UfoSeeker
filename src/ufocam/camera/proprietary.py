"""Adaptador propietario Asecam: POST /setPTZCmd (validado en el handoff).

Fallback cuando ONVIF falle y única vía probada para el focus motorizado
(FocusFarAutoOff/FocusNearAutoOff). Los tokens SOAP userid/passwd se derivan de
usuario/contraseña con `ufocam.camera.auth.soap_token` (DES-ECB "WebLogin"), así
que no hay nada que copiar a mano ni que caduque al cambiar la contraseña.

Solo stdlib: en una LAN de 1 ms no se necesita sesión keep-alive.
"""

from __future__ import annotations

import hashlib
import urllib.error
import urllib.request

HTTP_SUCCESS = {200, 202}
AUTH_ERROR = b"passwordError"   # 200 + este cuerpo = credenciales rechazadas

# Comandos confirmados en hardware
CMD_UP = "up"
CMD_DOWN = "down"
CMD_LEFT = "left"
CMD_RIGHT = "right"
CMD_ZOOM_TELE = "zoomtele"
CMD_ZOOM_WIDE = "zoomwide"
CMD_FOCUS_FAR = "FocusFarAutoOff"
CMD_FOCUS_NEAR = "FocusNearAutoOff"
CMD_STOP = "stop"


class ProprietaryPtz:
    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        soap_userid: str,
        soap_passwd: str,
        timeout: float = 3.0,
    ):
        self.url = f"http://{host}/setPTZCmd"
        self.timeout = timeout
        self._soap_userid = soap_userid
        self._soap_passwd = soap_passwd
        password_md5 = hashlib.md5(password.encode()).hexdigest().upper()
        cookies = {
            "DHLangCookie30": "English",
            f"ipc_{host}_username": user,
            f"ipc_{host}_password": password_md5,
            f"ipc_{host}_webLanguage": "en_us",
            f"ipc_{host}_KeepScale": "0",
        }
        self._headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": f"http://{host}",
            "Referer": f"http://{host}/",
            "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()),
        }

    def send(self, command: str, speed: int = 1) -> None:
        """Lanza RuntimeError si la cámara no acepta el comando."""
        speed_xml = ""
        if command != CMD_STOP:
            speed_xml = f"<panspeed>{speed}</panspeed><tiltspeed>{speed}</tiltspeed>"
        envelope = (
            '<?xml version="1.0"?>'
            '<soap:Envelope xmlns:soap="http://www.w3.org/2001/12/soap-envelope">'
            "<soap:Header>"
            f"<userid>{self._soap_userid}</userid>"
            f"<passwd>{self._soap_passwd}</passwd>"
            "</soap:Header>"
            f"<soap:Body><xml><cmd>{command}</cmd>{speed_xml}</xml></soap:Body>"
            "</soap:Envelope>"
        )
        req = urllib.request.Request(self.url, envelope.encode(), self._headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                if resp.status not in HTTP_SUCCESS:
                    raise RuntimeError(f"/setPTZCmd {command!r}: HTTP {resp.status}")
                body = resp.read(64)
        except urllib.error.HTTPError as e:
            if e.code not in HTTP_SUCCESS:
                raise RuntimeError(f"/setPTZCmd {command!r}: HTTP {e.code}") from e
            body = e.read(64)
        # Con tokens malos la cámara responde 200 y cuerpo 'passwordError' en vez
        # de un código de error: sin esta comprobación el fallo sería mudo.
        if AUTH_ERROR in body:
            raise RuntimeError(
                f"/setPTZCmd {command!r}: la cámara rechazó los tokens SOAP (passwordError)"
            )

    def stop(self) -> None:
        self.send(CMD_STOP)
