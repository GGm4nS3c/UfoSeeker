"""Cliente del API propietario de vídeo (ANJVISION/Asecam), puerto 80.

ONVIF no llega a casi nada de lo que ofrece el web UI de esta cámara: el día/noche
real, la reducción de ruido, el obturador, el WDR, el códec H265+, el control de QP
o el CBR/VBR solo se tocan por aquí. Peor: hay controles que ONVIF *acepta* y luego
ignora en silencio (ver docs/INVESTIGACION_CAMARA.md), así que para esos este es el
único camino que funciona.

Protocolo, copiado del propio frontend (`js/cameraConfig.js` y `js/encodeConfig.js`):

  - Envoltorio SOAP-ish por POST a `/<endpoint>`, con los tokens DES en la cabecera
    (ver `ufocam.camera.auth`).
  - Lectura: `getMediaVideoConfig` devuelve UN documento `<Video>` con todo dentro:
    `<Capture>` (imagen/exposición/IR-cut), `<Encode><EncodeConfig Stream="N">`
    (los tres flujos), `<AdvanceEncodeConfig>` (perfil H264/H265) y `<CodeList>`
    (la tabla de capacidades: qué resoluciones, fps y bitrates admite cada códec).
  - Escritura: leer-modificar-reescribir. Se mutan atributos y se reenvía **el
    documento completo**; mandar solo el bloque afectado no surte efecto. Cambia
    únicamente el endpoint de destino según qué se toque:
      `<Capture>`                        → `setMediaVideoCaptureConfig`
      `<EncodeConfig>`/`<AdvanceEncodeConfig>` → `setMediaVideoEncodeConfig`
  - `setIRCutManual_DayNight` es la excepción: cuerpo en texto plano, `DayMode` o
    `NightMode`, y solo obedece con `IrcutMode=3` (Manual).

Trampa de este firmware: un endpoint inexistente responde HTTP 202 con cuerpo vacío,
y los endpoints de acción responden igual cuando tienen éxito. Con credenciales malas
responde HTTP 200 y cuerpo `passwordError`, no un código de error.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from ufocam.camera.auth import soap_token

GET_CONFIG = "getMediaVideoConfig"
SET_CAPTURE = "setMediaVideoCaptureConfig"
SET_ENCODE = "setMediaVideoEncodeConfig"
SET_DAY_NIGHT = "setIRCutManual_DayNight"

AUTH_ERROR = b"passwordError"

DAY_MODE = "DayMode"
NIGHT_MODE = "NightMode"

IRCUT_MANUAL = 3        # valor de `IrcutMode` sin el cual `set_day_night` no obedece

MAIN_STREAM = 1
SUB_STREAM = 2
THIRD_STREAM = 3


class VideoConfigError(RuntimeError):
    """Fallo hablando con el API propietario de vídeo."""


@dataclass(frozen=True)
class StreamCapability:
    """Una fila de `<CodeList>`: los límites reales de una combinación concreta.

    El firmware la publica por (flujo, códec, resolución), así que es la única
    fuente honesta para los topes de fps y bitrate — nada de valores inventados.
    """

    stream: int
    codec: str
    resolution: str
    fps_default: int
    fps_min: int
    fps_max: int
    bitrate_default: int
    bitrate_min: int
    bitrate_max: int


class VideoConfig:
    """Lee y escribe el documento `<Video>` de la cámara."""

    def __init__(self, host: str, user: str, password: str, timeout: float = 8.0):
        self.host = host
        self.timeout = timeout
        self._userid = soap_token(user)
        self._passwd = soap_token(password)
        self._headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"http://{host}/",
        }

    # ---------- transporte ----------

    def _post(self, endpoint: str, body: str) -> str:
        envelope = (
            '<?xml version="1.0"?>'
            '<soap:Envelope xmlns:soap="http://www.w3.org/2001/12/soap-envelope">'
            f"<soap:Header><userid>{self._userid}</userid>"
            f"<passwd>{self._passwd}</passwd></soap:Header>"
            f"<soap:Body>{body}</soap:Body>"
            "</soap:Envelope>"
        )
        req = urllib.request.Request(
            f"http://{self.host}/{endpoint}", envelope.encode(), self._headers
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raw = e.read()
        except OSError as e:
            raise VideoConfigError(f"/{endpoint}: sin respuesta ({e})") from e
        if AUTH_ERROR in raw:
            raise VideoConfigError(f"/{endpoint}: la cámara rechazó las credenciales")
        return raw.decode("utf-8", "replace")

    # ---------- lectura ----------

    def read_document(self) -> str:
        """Documento `<Video>` completo, tal cual lo devuelve la cámara."""
        doc = self._post(GET_CONFIG, "<xml></xml>")
        if "<Capture" not in doc:
            raise VideoConfigError(
                f"{GET_CONFIG} no devolvió un bloque <Capture> (¿firmware distinto?)"
            )
        return doc

    def read(self) -> dict[str, str]:
        """Atributos actuales de `<Capture>` como diccionario de cadenas."""
        return parse_capture(self.read_document())

    def read_stream(self, stream: int) -> dict[str, str]:
        """Atributos del `<EncodeConfig Stream="N">` pedido."""
        return parse_stream(self.read_document(), stream)

    def read_advanced(self) -> dict[str, str]:
        """Atributos de `<AdvanceEncodeConfig>` (perfil H264/H265, antivaho…)."""
        return parse_advanced(self.read_document())

    def read_capabilities(self) -> list[StreamCapability]:
        """Tabla `<CodeList>`: qué admite cada combinación de flujo/códec/resolución."""
        return parse_capabilities(self.read_document())

    # ---------- escritura ----------

    def write(self, changes: dict[str, object]) -> dict[str, str]:
        """Aplica cambios sobre `<Capture>` y devuelve los atributos releídos.

        Lanza KeyError si algún atributo no existe en el documento de la cámara:
        preferible a mandar un campo que el firmware descartaría en silencio.
        """
        if not changes:
            return self.read()
        doc = _mutate(self.read_document(), _find_capture, changes)
        self._post(SET_CAPTURE, doc)
        return self.read()

    def write_stream(self, stream: int, changes: dict[str, object]) -> dict[str, str]:
        """Aplica cambios sobre un `<EncodeConfig>` y devuelve sus atributos releídos."""
        if not changes:
            return self.read_stream(stream)
        doc = _mutate(self.read_document(), lambda d: _find_stream(d, stream), changes)
        self._post(SET_ENCODE, doc)
        return self.read_stream(stream)

    def write_advanced(self, changes: dict[str, object]) -> dict[str, str]:
        """Aplica cambios sobre `<AdvanceEncodeConfig>`. Mismo endpoint que el encoder."""
        if not changes:
            return self.read_advanced()
        doc = _mutate(self.read_document(), _find_advanced, changes)
        self._post(SET_ENCODE, doc)
        return self.read_advanced()

    def write_all(
        self,
        capture: dict[str, object] | None = None,
        streams: dict[int, dict[str, object]] | None = None,
        advanced: dict[str, object] | None = None,
    ) -> None:
        """Escribe imagen y codificador en el mínimo de viajes posible.

        Capture y Encode viven en el mismo documento pero se guardan por endpoints
        distintos, así que hacen falta dos POST; lo que se evita aquí es releer el
        documento entre medias, que es lo caro y lo que abre la ventana a pisar
        cambios ajenos.
        """
        doc = self.read_document()
        if capture:
            doc = _mutate(doc, _find_capture, capture)
        for stream, changes in (streams or {}).items():
            if changes:
                doc = _mutate(doc, lambda d, s=stream: _find_stream(d, s), changes)
        if advanced:
            doc = _mutate(doc, _find_advanced, advanced)
        if capture:
            self._post(SET_CAPTURE, doc)
        if streams or advanced:
            self._post(SET_ENCODE, doc)

    def set_day_night(self, mode: str) -> None:
        """Fuerza día o noche. Requiere `IrcutMode=IRCUT_MANUAL`; si no, se ignora."""
        if mode not in (DAY_MODE, NIGHT_MODE):
            raise ValueError(f"modo inválido: {mode!r}")
        self._post(SET_DAY_NIGHT, mode)


# ---------- localización de elementos dentro del documento ----------


def _find_capture(document: str) -> tuple[int, int]:
    start = document.find("<Capture")
    if start < 0:
        raise VideoConfigError("el documento no contiene un elemento <Capture>")
    return start, document.find(">", start)


def _find_advanced(document: str) -> tuple[int, int]:
    start = document.find("<AdvanceEncodeConfig")
    if start < 0:
        raise VideoConfigError("el documento no contiene <AdvanceEncodeConfig>")
    return start, document.find(">", start)


def _find_stream(document: str, stream: int) -> tuple[int, int]:
    """El orden de los `<EncodeConfig>` no está garantizado: se busca por Stream."""
    for match in re.finditer(r"<EncodeConfig\b[^>]*>", document):
        if _attrs(match.group(0)).get("Stream") == str(stream):
            return match.start(), match.end() - 1
    raise VideoConfigError(f"el documento no contiene <EncodeConfig Stream={stream}>")


def _mutate(document: str, locate, changes: dict[str, object]) -> str:
    """Devuelve el documento entero con los atributos del elemento localizado ya cambiados."""
    start, end = locate(document)
    head = document[start : end + 1]
    for key, value in changes.items():
        head, n = re.subn(rf'\b{re.escape(key)}="[^"]*"', f'{key}="{value}"', head, count=1)
        if not n:
            raise KeyError(f"la cámara no expone el atributo {key!r}")
    return document[:start] + head + document[end + 1 :]


# ---------- análisis ----------


def _attrs(fragment: str) -> dict[str, str]:
    return dict(re.findall(r'(\w+)="([^"]*)"', fragment))


def parse_capture(document: str) -> dict[str, str]:
    """Extrae los atributos del elemento `<Capture>` de un documento `<Video>`."""
    start, end = _find_capture(document)
    return _attrs(document[start : end + 1])


def parse_stream(document: str, stream: int) -> dict[str, str]:
    """Extrae los atributos del `<EncodeConfig Stream="N">` pedido."""
    start, end = _find_stream(document, stream)
    return _attrs(document[start : end + 1])


def parse_advanced(document: str) -> dict[str, str]:
    """Extrae los atributos de `<AdvanceEncodeConfig>`."""
    start, end = _find_advanced(document)
    return _attrs(document[start : end + 1])


def parse_capabilities(document: str) -> list[StreamCapability]:
    """Convierte las filas `<CodeList>` en capacidades tipadas.

    Ojo con la numeración: `<CodeList>` cuenta los flujos desde 0 y `<EncodeConfig>`
    desde 1. Aquí se normaliza todo al criterio de `<EncodeConfig>` (1, 2, 3) para
    que el resto del programa no tenga que acordarse de la diferencia.
    """
    caps = []
    for match in re.finditer(r"<CodeList\b[^>]*>", document):
        a = _attrs(match.group(0))
        try:
            caps.append(
                StreamCapability(
                    stream=int(a["Stream"]) + 1,
                    codec=a["EncodeFormat"],
                    resolution=a["Resolution"],
                    fps_default=int(a["FrameRate"]),
                    fps_min=int(a["MinFrameRate"]),
                    fps_max=int(a["MaxFrameRate"]),
                    bitrate_default=int(a["BitRate"]),
                    bitrate_min=int(a["MinBitRate"]),
                    bitrate_max=int(a["MaxBitRate"]),
                )
            )
        except (KeyError, ValueError):
            continue   # fila incompleta: mejor ignorarla que inventarle límites
    return caps
