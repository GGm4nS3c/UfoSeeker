"""El patrón leer-modificar-reescribir del API propietario de vídeo.

Lo crítico que se comprueba aquí es que se reenvía el DOCUMENTO ENTERO: mandar solo
el bloque afectado hace que la cámara acepte la petición y no cambie nada. Y que
cada bloque va a su endpoint (Capture y Encode se guardan por separado aunque
viajen dentro del mismo documento).
"""

import pytest

from ufocam.camera.video_config import (
    DAY_MODE,
    SET_CAPTURE,
    SET_DAY_NIGHT,
    SET_ENCODE,
    VideoConfig,
    VideoConfigError,
    parse_advanced,
    parse_capabilities,
    parse_capture,
    parse_stream,
)

DOC = (
    '<?xml version="1.0"?><Video>'
    '<Encode>'
    '<EncodeConfig Stream="1" Enable="1" Resolution="3840X2160" EncodeFormat="H265" '
    'BitRateControl="VBR" Initquant="80" qp_enable="0" qp_min="30" qp_max="51" '
    'BitRate="12288" FrameRate="20"/>'
    '<EncodeConfig Stream="2" Enable="0" Resolution="720X480" EncodeFormat="H265" '
    'BitRateControl="VBR" Initquant="80" qp_enable="0" qp_min="30" qp_max="51" '
    'BitRate="500" FrameRate="20"/>'
    '</Encode>'
    '<AdvanceEncodeConfig EncodeProfile="0" DisablePrivateData="1"/>'
    '<Capture Brightness="128" Contrast="128" TNF="128" SNF="128" IrcutMode="3" '
    'shutter_speed_day="2307" gainValue="1000"/>'
    '<CodeList Resolution="3840X2160" EncodeFormat="H265" Stream="0" BitRate="6000" '
    'MinBitRate="512" MaxBitRate="12288" FrameRate="20" MinFrameRate="5" MaxFrameRate="20"/>'
    '<CodeList Resolution="1080P" EncodeFormat="H264" Stream="0" BitRate="2500" '
    'MinBitRate="224" MaxBitRate="8192" FrameRate="25" MinFrameRate="5" MaxFrameRate="60"/>'
    '<CodeList Resolution="ROTA" EncodeFormat="H264" Stream="0"/>'
    "<Cola>no tocar</Cola></Video>"
)


class FakeCamera(VideoConfig):
    """Sustituye el transporte de red por un registro de llamadas."""

    def __init__(self, document=DOC):
        super().__init__("10.0.0.1", "admin", "test-password")
        self.document = document
        self.calls: list[tuple[str, str]] = []

    def _post(self, endpoint, body):
        self.calls.append((endpoint, body))
        return self.document

    def sent(self, endpoint: str) -> str:
        """Cuerpo de la escritura. write() relee después, así que no vale la última."""
        escrituras = [b for e, b in self.calls if e == endpoint]
        assert escrituras, f"no se llegó a escribir en {endpoint}"
        return escrituras[-1]


# ---------- <Capture> ----------


def test_parse_capture_extrae_todos_los_atributos():
    attrs = parse_capture(DOC)
    assert attrs["Brightness"] == "128"
    assert attrs["IrcutMode"] == "3"
    assert attrs["shutter_speed_day"] == "2307"
    assert len(attrs) == 7


def test_parse_capture_sin_bloque_capture():
    with pytest.raises(VideoConfigError):
        parse_capture("<Video><Encode/></Video>")


def test_write_reenvia_el_documento_entero():
    cam = FakeCamera()
    cam.write({"Brightness": 200})
    body = cam.sent(SET_CAPTURE)
    assert body.startswith('<?xml version="1.0"?><Video>')
    assert "<Cola>no tocar</Cola>" in body, "se perdió el resto del documento"
    assert "<EncodeConfig" in body


def test_write_solo_cambia_el_atributo_pedido():
    cam = FakeCamera()
    cam.write({"Brightness": 200})
    enviado = parse_capture(cam.sent(SET_CAPTURE))
    assert enviado["Brightness"] == "200"
    assert enviado["Contrast"] == "128"
    assert enviado["TNF"] == "128"


def test_write_admite_varios_atributos():
    cam = FakeCamera()
    cam.write({"TNF": 0, "SNF": 0})
    enviado = parse_capture(cam.sent(SET_CAPTURE))
    assert enviado["TNF"] == "0"
    assert enviado["SNF"] == "0"


def test_write_rechaza_atributo_inexistente():
    """Mejor fallar que mandar un campo que el firmware descartaría en silencio."""
    cam = FakeCamera()
    with pytest.raises(KeyError):
        cam.write({"NoExiste": 1})


def test_write_no_confunde_atributos_con_prefijo_comun():
    cam = FakeCamera()
    cam.write({"SNF": 5})
    enviado = parse_capture(cam.sent(SET_CAPTURE))
    assert enviado["SNF"] == "5"
    assert enviado["TNF"] == "128"


def test_write_vacio_no_escribe_nada():
    cam = FakeCamera()
    cam.write({})
    assert all(e != SET_CAPTURE for e, _ in cam.calls)


# ---------- <EncodeConfig> ----------


def test_parse_stream_localiza_por_atributo_no_por_orden():
    assert parse_stream(DOC, 1)["Resolution"] == "3840X2160"
    assert parse_stream(DOC, 2)["Resolution"] == "720X480"


def test_parse_stream_flujo_inexistente():
    with pytest.raises(VideoConfigError):
        parse_stream(DOC, 3)


def test_write_stream_va_al_endpoint_del_encoder():
    """Capture y Encode comparten documento pero NO endpoint."""
    cam = FakeCamera()
    cam.write_stream(1, {"BitRate": 6000})
    endpoints = [e for e, _ in cam.calls]
    assert SET_ENCODE in endpoints
    assert SET_CAPTURE not in endpoints


def test_write_stream_no_toca_los_otros_flujos():
    cam = FakeCamera()
    cam.write_stream(1, {"BitRate": 6000, "FrameRate": 15})
    body = cam.sent(SET_ENCODE)
    assert parse_stream(body, 1)["BitRate"] == "6000"
    assert parse_stream(body, 1)["FrameRate"] == "15"
    assert parse_stream(body, 2)["BitRate"] == "500", "se pisó el subflujo"
    assert parse_stream(body, 2)["FrameRate"] == "20"


def test_write_stream_conserva_capture():
    """El encoder viaja con el documento entero: la imagen no puede perderse."""
    cam = FakeCamera()
    cam.write_stream(1, {"EncodeFormat": "H264"})
    assert parse_capture(cam.sent(SET_ENCODE))["Brightness"] == "128"


def test_write_stream_rechaza_atributo_inexistente():
    cam = FakeCamera()
    with pytest.raises(KeyError):
        cam.write_stream(1, {"NoExiste": 1})


# ---------- <AdvanceEncodeConfig> ----------


def test_parse_advanced():
    assert parse_advanced(DOC)["EncodeProfile"] == "0"


def test_write_advanced_va_al_endpoint_del_encoder():
    cam = FakeCamera()
    cam.write_advanced({"EncodeProfile": 1})
    assert parse_advanced(cam.sent(SET_ENCODE))["EncodeProfile"] == "1"


# ---------- <CodeList> ----------


def test_parse_capabilities_normaliza_la_numeracion_de_flujos():
    """CodeList cuenta desde 0 y EncodeConfig desde 1: se unifica al criterio de EncodeConfig."""
    caps = parse_capabilities(DOC)
    assert {c.stream for c in caps} == {1}


def test_parse_capabilities_lee_los_limites_reales():
    cap = next(c for c in parse_capabilities(DOC) if c.resolution == "3840X2160")
    assert (cap.bitrate_min, cap.bitrate_default, cap.bitrate_max) == (512, 6000, 12288)
    assert (cap.fps_min, cap.fps_default, cap.fps_max) == (5, 20, 20)
    assert cap.codec == "H265"


def test_parse_capabilities_descarta_filas_incompletas():
    """Una fila sin límites no puede convertirse en un rango inventado."""
    assert all(c.resolution != "ROTA" for c in parse_capabilities(DOC))


# ---------- escritura combinada ----------


def test_write_all_lee_una_sola_vez_y_escribe_en_ambos_endpoints():
    cam = FakeCamera()
    cam.write_all(capture={"Brightness": 10}, streams={1: {"BitRate": 4096}})
    lecturas = [e for e, _ in cam.calls if e not in (SET_CAPTURE, SET_ENCODE)]
    assert len(lecturas) == 1, "no debe releer el documento entre escrituras"
    assert parse_capture(cam.sent(SET_CAPTURE))["Brightness"] == "10"
    assert parse_stream(cam.sent(SET_ENCODE), 1)["BitRate"] == "4096"


def test_write_all_manda_los_dos_bloques_en_ambos_post():
    """Ambos endpoints reciben el mismo documento ya mutado del todo."""
    cam = FakeCamera()
    cam.write_all(capture={"Brightness": 10}, streams={1: {"BitRate": 4096}})
    for endpoint in (SET_CAPTURE, SET_ENCODE):
        cuerpo = cam.sent(endpoint)
        assert parse_capture(cuerpo)["Brightness"] == "10"
        assert parse_stream(cuerpo, 1)["BitRate"] == "4096"


def test_write_all_sin_cambios_no_escribe():
    cam = FakeCamera()
    cam.write_all()
    assert all(e not in (SET_CAPTURE, SET_ENCODE) for e, _ in cam.calls)


# ---------- día/noche y credenciales ----------


def test_day_night_manda_texto_plano():
    cam = FakeCamera()
    cam.set_day_night(DAY_MODE)
    assert cam.calls[-1] == (SET_DAY_NIGHT, DAY_MODE)


def test_day_night_rechaza_modo_invalido():
    cam = FakeCamera()
    with pytest.raises(ValueError):
        cam.set_day_night("Fiesta")


def test_credenciales_rechazadas_lanzan_error():
    """La cámara contesta HTTP 200 con 'passwordError': no puede pasar por éxito."""
    import urllib.request

    class Resp:
        def read(self):
            return b"passwordError"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    cam = VideoConfig("10.0.0.1", "admin", "mala")
    original = urllib.request.urlopen
    urllib.request.urlopen = lambda *a, **k: Resp()
    try:
        with pytest.raises(VideoConfigError, match="credenciales"):
            cam.read()
    finally:
        urllib.request.urlopen = original
