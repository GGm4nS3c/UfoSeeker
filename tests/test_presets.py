"""Los presets aplican el día/noche por la vía que responde, no por ONVIF.

El IR-cut de ONVIF se probó contra el hardware y no mueve nada (acepta ON/OFF/AUTO,
el readback se queda en `OFF`, la imagen no cambia). Lo que sí funciona es
`setIRCutManual_DayNight`, que solo obedece con `IrcutMode=3`. Estas pruebas fijan
esa secuencia para que nadie la deshaga sin darse cuenta.
"""

from __future__ import annotations

import pytest

from ufocam.camera.onvif_client import EncoderConfig
from ufocam.camera.video_config import DAY_MODE, IRCUT_MANUAL, NIGHT_MODE
from ufocam.services import presets


class FakeVideo:
    """`VideoConfig` de mentira: apunta lo que se le pide y desde qué modo partía."""

    def __init__(self, ircut_mode: int = 0, falla: Exception | None = None):
        self.ircut_mode = ircut_mode
        self.falla = falla
        self.pasos: list[tuple[str, object]] = []

    def write(self, changes: dict[str, object]) -> dict[str, str]:
        self.pasos.append(("write", dict(changes)))
        if self.falla:
            raise self.falla
        self.ircut_mode = int(changes["IrcutMode"])
        return {"IrcutMode": str(self.ircut_mode)}

    def set_day_night(self, mode: str) -> None:
        self.pasos.append(("day_night", mode))


class FakeOnvif:
    """Encoder que devuelve lo que se le pidió: aquí no se prueba el firmware."""

    def __init__(self):
        self.cfg = EncoderConfig(
            token="VideoEncodeMain", codec="H265", width=3840, height=2160,
            gov_length=20, fps_limit=20, bitrate_kbps=6000, quality=50, profile="High",
        )
        self.pasos: list[tuple[str, object]] = []

    def get_encoder(self, token: str) -> EncoderConfig:
        return self.cfg

    def set_encoder(self, cfg: EncoderConfig) -> None:
        self.pasos.append(("encoder", cfg))
        self.cfg = cfg

    def set_manual_exposure(self, source: str, us: int) -> None:
        self.pasos.append(("exposicion", us))

    def set_auto_exposure(self, source: str) -> None:
        self.pasos.append(("exposicion", "AUTO"))


def _aplicar(preset, video=None, onvif=None):
    video = video or FakeVideo()
    onvif = onvif or FakeOnvif()
    _cfg, avisos = presets.apply_preset(onvif, video, preset, "VideoEncodeMain", "VideoSourceMain")
    return video, onvif, avisos


@pytest.mark.parametrize(
    "clave, esperado", [("night", NIGHT_MODE), ("day", DAY_MODE)]
)
def test_cada_preset_pide_su_modo_tras_dejar_el_ircut_en_manual(clave, esperado):
    video, _onvif, avisos = _aplicar(presets.PRESETS[clave])
    assert video.pasos == [
        ("write", {"IrcutMode": IRCUT_MANUAL}),   # sin esto la cámara ignora lo siguiente
        ("day_night", esperado),
    ]
    assert avisos == []


def test_el_dia_noche_va_antes_que_encoder_y_exposicion():
    """Cambiar de día a noche mueve el obturador solo: el preset manda al final."""
    video, onvif, _ = _aplicar(presets.NIGHT)
    assert [p[0] for p in video.pasos] == ["write", "day_night"]
    assert [p[0] for p in onvif.pasos] == ["encoder", "exposicion"]


def test_si_la_camara_no_acepta_manual_se_avisa_y_no_se_pide_el_modo():
    """Pedir día/noche con otro IrcutMode no da error: se traga la orden en silencio."""
    class Terca(FakeVideo):
        def write(self, changes):
            self.pasos.append(("write", dict(changes)))
            return {"IrcutMode": "1"}

    video, onvif, avisos = _aplicar(presets.NIGHT, video=Terca())
    assert [p[0] for p in video.pasos] == ["write"]
    assert len(avisos) == 1 and "Manual" in avisos[0]
    assert [p[0] for p in onvif.pasos] == ["encoder", "exposicion"], "el resto se aplica igual"


def test_un_fallo_de_red_en_el_ircut_no_tumba_el_preset():
    """El códec y la exposición son lo que decide si se ve algo: se aplican igual."""
    _video, onvif, avisos = _aplicar(
        presets.DAY, video=FakeVideo(falla=OSError("sin respuesta"))
    )
    assert len(avisos) == 1 and "sin respuesta" in avisos[0]
    assert ("exposicion", presets.DAY.exposure_us) in onvif.pasos


def test_no_queda_ni_rastro_del_ircut_de_onvif():
    """Si vuelve, vuelve el bug: el preset de noche dejaba la imagen en color."""
    onvif = FakeOnvif()          # no tiene set_ircut: si alguien lo llama, AttributeError
    assert not hasattr(onvif, "set_ircut")
    _aplicar(presets.NIGHT, onvif=onvif)
