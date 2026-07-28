"""Presets Día/Noche: valores por defecto recomendados (investigación §11).

Los controles de la UI son libres dentro de los rangos anunciados; estos
presets solo son puntos de partida. Cada aplicación sigue el ciclo
set → releer → (el llamador mide y reinicia el pipeline).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ufocam.camera.onvif_client import AsecamOnvif, EncoderConfig
from ufocam.camera.video_config import DAY_MODE, IRCUT_MANUAL, NIGHT_MODE, VideoConfig


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    codec: str
    width: int
    height: int
    fps: int
    gov: int
    bitrate_kbps: int
    exposure_mode: str          # "AUTO" | "MANUAL"
    exposure_us: int | None
    day_night: str              # DAY_MODE | NIGHT_MODE


NIGHT = Preset(
    key="night",
    label="🌙 Noche / búsqueda",
    codec="H265", width=3840, height=2160, fps=20, gov=20, bitrate_kbps=6000,
    # AUTO de fábrica: se adapta a luna/nubes con techo fijo de 100 ms (~10-12 fps)
    exposure_mode="AUTO", exposure_us=None,
    day_night=NIGHT_MODE,
)

DAY = Preset(
    key="day",
    label="☀️ Día / seguimiento",
    # En esta unidad el filtro IR-cut está atascado fuera del camino óptico, así
    # que el día sigue saliendo magenta por mucho que se pida DayMode: es mecánico.
    # Remedio a mano mientras tanto: Saturación 0 (blanco y negro limpio).
    codec="H265", width=1920, height=1080, fps=60, gov=60, bitrate_kbps=6000,
    exposure_mode="MANUAL", exposure_us=2000,
    day_night=DAY_MODE,
)

PRESETS = {p.key: p for p in (NIGHT, DAY)}


def _apply_day_night(video: VideoConfig, preset: Preset) -> list[str]:
    """Pone la cámara en día o noche por la vía propietaria. Devuelve advertencias.

    Aquí se usaba el IR-cut de ONVIF (`SetImagingSettings/IrCutFilter`). Medido
    contra el hardware: la cámara acepta ON/OFF/AUTO, responde sin error y no pasa
    nada — el readback se queda siempre en `OFF` y el color no cambia. El único
    mando que sí mueve el estado día/noche es `setIRCutManual_DayNight`, y solo
    obedece con el IR-cut en Manual, así que hay que dejarlo ahí antes de pedirlo.

    Va primero, antes del encoder y la exposición: cambiar de día a noche mueve el
    obturador de la cámara por su cuenta, y así el preset tiene la última palabra.

    Los fallos se devuelven como advertencia y no cortan el preset: el códec y la
    exposición son lo que de verdad decide si se ve algo.
    """
    try:
        capture = video.write({"IrcutMode": IRCUT_MANUAL})
    except Exception as exc:
        return [f"IR-cut no se pudo poner en Manual, día/noche sin aplicar: {exc}"]

    quedo = capture.get("IrcutMode")
    if quedo != str(IRCUT_MANUAL):
        aviso = (f"la cámara dejó IrcutMode en {quedo!r} en vez de {IRCUT_MANUAL} "
                 f"(Manual): ignorará el día/noche del preset")
        return [aviso]

    try:
        video.set_day_night(preset.day_night)
    except Exception as exc:
        return [f"día/noche no aplicado: {exc}"]
    return []


def apply_preset(
    onvif: AsecamOnvif,
    video: VideoConfig,
    preset: Preset,
    encoder_token: str,
    source_token: str,
) -> tuple[EncoderConfig, list[str]]:
    """Aplica el preset y devuelve (config releída, advertencias).

    Llamar desde un hilo de trabajo: son varias operaciones de red y el
    encoder tarda ~2-4 s en reiniciar el stream.
    """
    warnings = _apply_day_night(video, preset)

    current = onvif.get_encoder(encoder_token)
    profile = "High" if preset.codec == "H265" else "Main"
    onvif.set_encoder(replace(
        current,
        codec=preset.codec, width=preset.width, height=preset.height,
        fps_limit=preset.fps, gov_length=preset.gov,
        bitrate_kbps=preset.bitrate_kbps, profile=profile,
    ))

    if preset.exposure_mode == "MANUAL" and preset.exposure_us is not None:
        onvif.set_manual_exposure(source_token, preset.exposure_us)
    else:
        onvif.set_auto_exposure(source_token)

    applied_cfg = onvif.get_encoder(encoder_token)
    if (applied_cfg.width, applied_cfg.height) != (preset.width, preset.height):
        warnings.append(f"resolución aplicada {applied_cfg.width}x{applied_cfg.height}")
    if applied_cfg.fps_limit != preset.fps:
        warnings.append(
            f"fps clampado por firmware a {applied_cfg.fps_limit} (escalera §5)"
        )
    return applied_cfg, warnings
