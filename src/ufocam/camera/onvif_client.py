"""Cliente ONVIF para la Asecam MC800S_AF, limitado a operaciones VALIDADAS.

Cada método de escritura aquí presente fue probado contra el hardware el
2026-07-25 (ver docs/INVESTIGACION_CAMARA.md). Reglas que este cliente encapsula:

- Encoder siempre por Media2; Media1 reporta datos falsos en este firmware.
- GovLength ≥ 1×fps o el firmware lo sustituye por 4×fps.
- Exposición: solo el modo MANUAL obedece; el techo AUTO se ignora en silencio.
- Tras cada set, el llamador debe releer (get_*) y medir el stream: el firmware
  puede aceptar un valor y aplicar otro (clamps de la escalera de fps).
- PTZ: solo velocidad continua; la posición de GetStatus es siempre (0,0).
"""

from __future__ import annotations

import re
import time
import urllib.error
from dataclasses import dataclass

from ufocam.camera.soap import SoapTransport, block, tag


def _parse_range(text: str) -> tuple[int, int]:
    lo, _, hi = text.partition("-")
    return int(lo), int(hi or lo)


@dataclass
class EncoderConfig:
    token: str
    codec: str        # "H264" | "H265"
    width: int
    height: int
    gov_length: int
    fps_limit: int
    bitrate_kbps: int
    quality: int
    profile: str      # "Main" | "High"


@dataclass
class ExposureState:
    mode: str                 # "AUTO" | "MANUAL"
    exposure_time_us: int
    min_us: int
    max_us: int


@dataclass
class StreamProfile:
    token: str
    name: str
    encoder_token: str
    video_source_token: str
    ptz_token: str | None


class AsecamOnvif:
    def __init__(self, host: str, port: int = 80, timeout: float = 10.0):
        self.soap = SoapTransport(host, port, timeout)

    # ---------- Device ----------

    def device_information(self) -> dict[str, str | None]:
        r = self.soap.request("/Device", "<tds:GetDeviceInformation/>")
        return {k: tag(r, k) for k in
                ("Manufacturer", "Model", "FirmwareVersion", "SerialNumber", "HardwareId")}

    # ---------- Media2 (perfiles y encoder) ----------

    def profiles(self) -> list[StreamProfile]:
        r = self.soap.request("/Media2", "<tr2:GetProfiles><tr2:Type>All</tr2:Type></tr2:GetProfiles>")
        result = []
        for m in re.finditer(r'<trt2:Profiles[^>]*token="([^"]+)"(.*?)</trt2:Profiles>', r, re.DOTALL):
            token, body = m.groups()
            enc = re.search(r'<trt2:VideoEncoder token="([^"]+)"', body)
            src = re.search(r"<tt:SourceToken>([^<]+)</tt:SourceToken>", body)
            ptz = re.search(r'<trt2:PTZ token="([^"]+)"', body)
            result.append(StreamProfile(
                token=token,
                name=tag(body, "Name") or token,
                encoder_token=enc.group(1) if enc else "",
                video_source_token=src.group(1) if src else "",
                ptz_token=ptz.group(1) if ptz else None,
            ))
        return result

    def get_encoder(self, token: str) -> EncoderConfig:
        r = self.soap.request("/Media2", "<tr2:GetProfiles><tr2:Type>All</tr2:Type></tr2:GetProfiles>")
        m = re.search(rf'<trt2:VideoEncoder token="{token}"([^>]*)>(.*?)</trt2:VideoEncoder>', r, re.DOTALL)
        if not m:
            raise LookupError(f"encoder {token!r} no encontrado")
        attrs, body = m.groups()
        res = block(body, "Resolution")
        rc = block(body, "RateControl")
        gov = re.search(r'GovLength="(\d+)"', attrs)
        prof = re.search(r'Profile="(\w+)"', attrs)
        return EncoderConfig(
            token=token,
            codec=tag(body, "Encoding") or "?",
            width=int(tag(res, "Width") or 0),
            height=int(tag(res, "Height") or 0),
            gov_length=int(gov.group(1)) if gov else 0,
            fps_limit=int(tag(rc, "FrameRateLimit") or 0),
            bitrate_kbps=int(tag(rc, "BitrateLimit") or 0),
            quality=int(float(tag(body, "Quality") or 0)),
            profile=prof.group(1) if prof else "Main",
        )

    def set_encoder(self, cfg: EncoderConfig, retries: int = 3) -> None:
        """Aplica configuración de encoder. El firmware reinicia el stream (~2-4 s).

        Reintenta ante HTTP 400 transitorios (la cámara ocupada reconfigurando).
        El llamador debe releer con get_encoder() y medir la cadencia real.
        """
        if cfg.gov_length < cfg.fps_limit:
            raise ValueError(
                f"GovLength {cfg.gov_length} < fps {cfg.fps_limit}: "
                "este firmware lo sustituiría por 4×fps (ver investigación §6)"
            )
        body = (
            f'<tr2:SetVideoEncoderConfiguration>'
            f'<tr2:Configuration token="{cfg.token}" GovLength="{cfg.gov_length}" Profile="{cfg.profile}">'
            f'<tt:Name>{cfg.token}</tt:Name><tt:UseCount>1</tt:UseCount>'
            f'<tt:Encoding>{cfg.codec}</tt:Encoding>'
            f'<tt:Resolution><tt:Width>{cfg.width}</tt:Width><tt:Height>{cfg.height}</tt:Height></tt:Resolution>'
            f'<tt:RateControl ConstantBitRate="false">'
            f'<tt:FrameRateLimit>{cfg.fps_limit}</tt:FrameRateLimit>'
            f'<tt:BitrateLimit>{cfg.bitrate_kbps}</tt:BitrateLimit></tt:RateControl>'
            f'<tt:Quality>{cfg.quality}</tt:Quality></tr2:Configuration>'
            f'</tr2:SetVideoEncoderConfiguration>'
        )
        last: Exception | None = None
        for _ in range(retries):
            try:
                self.soap.request("/Media2", body)
                return
            except urllib.error.HTTPError as e:
                last = e
                time.sleep(3)
        raise RuntimeError(f"set_encoder agotó reintentos: {last}")

    def get_encoder_options(self, token: str) -> dict[str, dict]:
        """Opciones anunciadas por códec: base para construir la UI dinámica.

        Devuelve {"H264": {...}, "H265": {...}} con resoluciones, rangos de
        gov/fps/bitrate/quality. Recordar: lo anunciado no garantiza lo
        entregado (escalera real en docs/INVESTIGACION_CAMARA.md §5).
        """
        r = self.soap.request(
            "/Media2",
            f"<tr2:GetVideoEncoderConfigurationOptions>"
            f"<tr2:ConfigurationToken>{token}</tr2:ConfigurationToken>"
            f"</tr2:GetVideoEncoderConfigurationOptions>",
        )
        result: dict[str, dict] = {}
        for m in re.finditer(r"<trt2:Options\b[^>]*>(.*?)</trt2:Options>", r, re.DOTALL):
            body = m.group(1)
            codec = tag(body, "Encoding")
            if not codec:
                continue
            gov = re.search(r"GovLengthRange>([\d-]+)<", body)
            fps = re.search(r"FrameRatesSupported>([\d-]+)<", body)
            quality = block(body, "QualityRange")
            bitrate = block(body, "BitrateRange")
            result[codec] = {
                "resolutions": [
                    (int(w), int(h))
                    for w, h in re.findall(
                        r"<tt:Width>(\d+)</tt:Width>\s*<tt:Height>(\d+)</tt:Height>", body
                    )
                ],
                "gov_range": _parse_range(gov.group(1) if gov else "1-200"),
                "fps_range": _parse_range(fps.group(1) if fps else "1-60"),
                "quality_range": (
                    int(float(tag(quality, "Min") or 10)),
                    int(float(tag(quality, "Max") or 100)),
                ),
                "bitrate_range": (
                    int(tag(bitrate, "Min") or 512),
                    int(tag(bitrate, "Max") or 12288),
                ),
            }
        return result

    def stream_uri(self, profile_token: str) -> str:
        r = self.soap.request(
            "/Media2",
            f"<tr2:GetStreamUri><tr2:Protocol>RtspUnicast</tr2:Protocol>"
            f"<tr2:ProfileToken>{profile_token}</tr2:ProfileToken></tr2:GetStreamUri>",
        )
        uri = tag(r, "Uri")
        if not uri:
            raise LookupError(f"sin URI para perfil {profile_token!r}")
        return uri

    # ---------- Imaging ----------

    def get_exposure(self, source_token: str) -> ExposureState:
        r = self._get_imaging(source_token)
        e = block(r, "Exposure")
        return ExposureState(
            mode=tag(e, "Mode") or "?",
            exposure_time_us=int(float(tag(e, "ExposureTime") or 0)),
            min_us=int(float(tag(e, "MinExposureTime") or 0)),
            max_us=int(float(tag(e, "MaxExposureTime") or 0)),
        )

    def set_manual_exposure(self, source_token: str, exposure_us: int) -> None:
        """Fija exposición manual en µs (100..100000). Único modo que obedece."""
        if not 100 <= exposure_us <= 100_000:
            raise ValueError("exposición fuera del rango del firmware (100..100000 µs)")
        self._set_exposure_block(
            source_token,
            "<tt:Exposure><tt:Mode>MANUAL</tt:Mode>"
            "<tt:MinExposureTime>100</tt:MinExposureTime>"
            "<tt:MaxExposureTime>100000</tt:MaxExposureTime>"
            f"<tt:ExposureTime>{exposure_us}</tt:ExposureTime></tt:Exposure>",
        )

    def set_auto_exposure(self, source_token: str) -> None:
        """Vuelve al AUTO de fábrica (techo fijo de 100 ms, no configurable)."""
        self._set_exposure_block(
            source_token,
            "<tt:Exposure><tt:Mode>AUTO</tt:Mode>"
            "<tt:MinExposureTime>100</tt:MinExposureTime>"
            "<tt:MaxExposureTime>100000</tt:MaxExposureTime></tt:Exposure>",
        )

    def get_ircut(self, source_token: str) -> str | None:
        """⚠️ Este firmware contesta siempre `OFF`, incluso en noche real (B/N)."""
        return tag(self._get_imaging(source_token), "IrCutFilter")

    def set_ircut(self, source_token: str, mode: str) -> None:
        """mode: ON (filtro puesto, día/color) | OFF (noche/IR pasa) | AUTO.

        ⚠️ Comprobado contra el hardware: **no hace nada**. La cámara acepta los
        tres valores sin error, el readback se queda en `OFF` y la imagen no
        cambia. Para el día/noche de verdad hay que usar
        `VideoConfig.set_day_night()`, que es lo que hace `services.presets`.
        Se conserva por si otro firmware sí lo implementa.
        """
        if mode not in ("ON", "OFF", "AUTO"):
            raise ValueError(f"modo IrCut inválido: {mode!r}")
        settings = block(self._get_imaging(source_token), "ImagingSettings")
        settings = re.sub(
            r"<tt:IrCutFilter>[^<]+</tt:IrCutFilter>",
            f"<tt:IrCutFilter>{mode}</tt:IrCutFilter>",
            settings,
        )
        self.soap.request(
            "/Imaging",
            f"<timg:SetImagingSettings><timg:VideoSourceToken>{source_token}</timg:VideoSourceToken>"
            f"<timg:ImagingSettings>{settings}</timg:ImagingSettings>"
            f"<timg:ForcePersistence>true</timg:ForcePersistence></timg:SetImagingSettings>",
        )

    def focus_move(self, source_token: str, speed: float) -> None:
        """Focus continuo vía Imaging.Move. Rango anunciado: 1..10.

        ⚠️ No verificado en hardware; el panel PTZ usa el adaptador
        propietario para focus hasta validar esto (dirección/signo incluidos).
        """
        self.soap.request(
            "/Imaging",
            f"<timg:Move><timg:VideoSourceToken>{source_token}</timg:VideoSourceToken>"
            f"<timg:Focus><tt:Continuous><tt:Speed>{speed}</tt:Speed></tt:Continuous></timg:Focus>"
            f"</timg:Move>",
        )

    def focus_stop(self, source_token: str) -> None:
        self.soap.request(
            "/Imaging",
            f"<timg:Stop><timg:VideoSourceToken>{source_token}</timg:VideoSourceToken></timg:Stop>",
        )

    def _get_imaging(self, source_token: str) -> str:
        return self.soap.request(
            "/Imaging",
            f"<timg:GetImagingSettings><timg:VideoSourceToken>{source_token}"
            f"</timg:VideoSourceToken></timg:GetImagingSettings>",
        )

    def _set_exposure_block(self, source_token: str, exposure_xml: str) -> None:
        # Eco del bloque completo con solo Exposure sustituido: este gSOAP
        # exige la secuencia entera de ImagingSettings para no ignorar el set.
        settings = block(self._get_imaging(source_token), "ImagingSettings")
        settings = re.sub(r"<tt:Exposure>.*?</tt:Exposure>", exposure_xml, settings, flags=re.DOTALL)
        self.soap.request(
            "/Imaging",
            f"<timg:SetImagingSettings><timg:VideoSourceToken>{source_token}</timg:VideoSourceToken>"
            f"<timg:ImagingSettings>{settings}</timg:ImagingSettings>"
            f"<timg:ForcePersistence>true</timg:ForcePersistence></timg:SetImagingSettings>",
        )

    # ---------- PTZ ----------

    def ptz_move(self, profile_token: str, pan: float, tilt: float, zoom: float = 0.0) -> None:
        """Velocidad continua, ejes en [-1, 1]. Un solo envío; la cámara sigue
        moviéndose hasta ptz_stop() o hasta su PTZTimeout interno."""
        self.soap.request(
            "/PTZ",
            f"<tptz:ContinuousMove><tptz:ProfileToken>{profile_token}</tptz:ProfileToken>"
            f'<tptz:Velocity><tt:PanTilt x="{pan}" y="{tilt}"/><tt:Zoom x="{zoom}"/></tptz:Velocity>'
            f"</tptz:ContinuousMove>",
        )

    def ptz_stop(self, profile_token: str) -> None:
        self.soap.request(
            "/PTZ",
            f"<tptz:Stop><tptz:ProfileToken>{profile_token}</tptz:ProfileToken>"
            f"<tptz:PanTilt>true</tptz:PanTilt><tptz:Zoom>true</tptz:Zoom></tptz:Stop>",
        )

    def ptz_auxiliary(self, profile_token: str, command: str) -> str:
        """Comandos anunciados por este firmware: tt:Wiper|On/Off, tt:Lamp|On/Off
        (Lamp = candidato a LED IR, pendiente de verificación visual)."""
        r = self.soap.request(
            "/PTZ",
            f"<tptz:SendAuxiliaryCommand><tptz:ProfileToken>{profile_token}</tptz:ProfileToken>"
            f"<tptz:AuxiliaryData>{command}</tptz:AuxiliaryData></tptz:SendAuxiliaryCommand>",
        )
        return tag(r, "AuxiliaryResponse") or ""
