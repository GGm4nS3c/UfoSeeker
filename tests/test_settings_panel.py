"""El panel de ajustes contra el documento real de la cámara.

Se usa una copia literal de la respuesta del MC800S_AF para que los rangos que se
comprueban aquí sean los que publica el firmware, no los que nos gustaría que
publicara. Todo va sin red: `_on_loaded` recibe el documento ya leído.
"""

from __future__ import annotations

import pytest

from ufocam.camera import catalog
from ufocam.camera.onvif_client import AsecamOnvif
from ufocam.camera.video_config import VideoConfig
from ufocam.ui.controls import BoundedSlider, ChoiceBox
from ufocam.ui.settings_panel import SettingsPanel

DOC = (
    '<?xml version="1.0"?><Video>'
    "<Encode>"
    '<EncodeConfig Stream="1" Enable="1" Resolution="3840X2160" EncodeFormat="H265" '
    'BitRateControl="VBR" Initquant="80" BitRateQuality="0" qp_enable="0" qp_min="30" '
    'qp_max="51" BitRate="6000" FrameRate="20"/>'
    '<EncodeConfig Stream="2" Enable="0" Resolution="720X480" EncodeFormat="H265" '
    'BitRateControl="VBR" Initquant="80" BitRateQuality="0" qp_enable="0" qp_min="30" '
    'qp_max="51" BitRate="500" FrameRate="20"/>'
    "</Encode>"
    '<AdvanceEncodeConfig EncodeProfile="0" DisablePrivateData="1"/>'
    '<Capture Brightness="128" Contrast="128" Saturation="128" Sharpness="128" '
    'TNF="128" SNF="128" BackLight="0" HLC="0" WDRMode="0" WDRValue="128" '
    'DfrogFlag="0" DfrogValue="128" HFlip="0" VFlip="0" WB_RGB="8421504" '
    'shutter_mode="0" shutter_speed_day="2307" shutter_mode_night="0" '
    'shutter_speed_night="1000" forct_antiflicker="0" TVSystem="1" '
    'videoEncodeMode="0" ispadvmode="0" face_exposure_sensitivity="60" '
    'cropxpix="0" cropypix="0" IrcutMode="3" IrcutNightStartTime="18:00:00" '
    'IrcutNightEndTime="08:00:00" IrcutSensitivity="50" IrcutKeepColor="0" '
    'IrcutOpenLedDelay="12" led_mode="0" led_brightness_mode="2" '
    'led_brightness_value="100" light_off_sensitivity="60"/>'
    '<CodeList Resolution="3840X2160" EncodeFormat="H265" Stream="0" BitRate="6000" '
    'MinBitRate="512" MaxBitRate="12288" FrameRate="20" MinFrameRate="5" MaxFrameRate="20"/>'
    '<CodeList Resolution="1080P" EncodeFormat="H265" Stream="0" BitRate="2500" '
    'MinBitRate="224" MaxBitRate="8192" FrameRate="25" MinFrameRate="5" MaxFrameRate="60"/>'
    '<CodeList Resolution="3840X2160" EncodeFormat="H264" Stream="0" BitRate="6000" '
    'MinBitRate="512" MaxBitRate="12288" FrameRate="20" MinFrameRate="5" MaxFrameRate="20"/>'
    '<CodeList Resolution="720X480" EncodeFormat="H265" Stream="1" BitRate="500" '
    'MinBitRate="64" MaxBitRate="1024" FrameRate="25" MinFrameRate="5" MaxFrameRate="30"/>'
    "</Video>"
)


@pytest.fixture
def panel(qt_app):
    p = SettingsPanel(
        AsecamOnvif("10.0.0.1"),
        VideoConfig("10.0.0.1", "admin", "test-password"),
        "VideoEncodeMain",
        "VideoSourceMain",
    )
    p._on_loaded((DOC, None))
    return p


def _stream(panel, key, stream=1):
    return panel._stream_widgets[stream][key]


# ---------- lo que el usuario pidió: barras acotadas por la cámara ----------


def test_el_bitrate_es_una_barra_con_los_limites_de_la_camara(panel):
    """512-12288 para H265 4K: exactamente lo que dice <CodeList>."""
    bitrate = _stream(panel, "BitRate")
    assert isinstance(bitrate, BoundedSlider)
    assert bitrate.range() == (512, 12288)
    assert bitrate.value() == 6000


def test_los_limites_del_bitrate_siguen_al_codec_y_la_resolucion(panel):
    """1080P declara otro rango (224-8192): la barra tiene que seguirlo."""
    _stream(panel, "Resolution").select("1080P")
    assert _stream(panel, "BitRate").range() == (224, 8192)
    assert _stream(panel, "FrameRate").range() == (5, 60)


def test_bajar_de_resolucion_avisa_si_recorta_el_bitrate(panel):
    """El límite es de la cámara y no se puede ensanchar, pero callarlo hace
    creer que el panel se ha estropeado."""
    avisos = []
    panel.status.connect(avisos.append)
    _stream(panel, "BitRate").setValue(12288)
    _stream(panel, "Resolution").select("1080P")
    assert _stream(panel, "BitRate").value() == 8192
    assert avisos and "12288" in avisos[-1] and "8192" in avisos[-1]


def test_si_el_valor_cabe_no_se_avisa_de_nada(panel):
    avisos = []
    panel.status.connect(avisos.append)
    _stream(panel, "BitRate").setValue(2000)
    _stream(panel, "Resolution").select("1080P")
    assert _stream(panel, "BitRate").value() == 2000
    assert not avisos


def test_cada_flujo_tiene_sus_propios_limites(panel):
    assert _stream(panel, "BitRate", stream=2).range() == (64, 1024)


def test_los_controles_de_imagen_son_barras_0_255(panel):
    for attr in ("Brightness", "Contrast", "Saturation", "Sharpness", "TNF", "SNF"):
        assert panel._capture_widgets[attr].range() == (0, 255), attr


def test_los_rangos_especiales_salen_del_firmware(panel):
    assert panel._capture_widgets["shutter_speed_day"].range() == (10, 10000)
    assert panel._capture_widgets["cropxpix"].range() == (0, 256)
    assert panel._capture_widgets["IrcutSensitivity"].range() == (0, 100)


# ---------- el bug del H264 ----------


def test_el_codec_se_selecciona_por_valor_no_por_texto(panel):
    """setCurrentText es un no-op silencioso; findData no."""
    combo = _stream(panel, "EncodeFormat")
    assert combo.current_value() == "H265"
    assert combo.select("H264")
    assert combo.current_value() == "H264"


def test_cambiar_de_codec_repuebla_las_resoluciones(panel):
    """El síntoma era quedarse con la lista vacía y el panel bloqueado."""
    _stream(panel, "EncodeFormat").select("H264")
    resoluciones = _stream(panel, "Resolution")
    assert resoluciones.count() > 0
    assert resoluciones.current_value() == "3840X2160"


def test_un_codec_desconocido_se_muestra_en_vez_de_ignorarse(panel):
    """Antes el combo se quedaba apuntando a otra cosa y no había forma de salir."""
    combo = _stream(panel, "EncodeFormat")
    aviso = combo.adopt("H266", "códec")
    assert aviso is not None
    assert combo.current_value() == "H266"


def test_un_bitrate_fuera_de_rango_no_se_recorta_en_silencio(panel):
    """La cámara llegó a reportar 0 y el panel lo convertía en 512 sin decirlo."""
    bitrate = _stream(panel, "BitRate")
    aviso = bitrate.adopt(0, "bitrate")
    assert aviso is not None and "0" in aviso
    assert bitrate.value() == 0, "el valor real de la cámara no puede falsearse"


# ---------- solo se escribe lo que se cambia ----------


def test_sin_tocar_nada_no_hay_nada_que_enviar(panel):
    capture, streams, advanced = panel._collect_changes()
    assert (capture, streams, advanced) == ({}, {}, {})


def test_se_envia_solo_el_control_tocado(panel):
    panel._capture_widgets["Brightness"].setValue(200)
    capture, streams, advanced = panel._collect_changes()
    assert capture == {"Brightness": 200}
    assert streams == {} and advanced == {}


def test_tocar_el_encoder_no_arrastra_la_imagen(panel):
    """Este es el mecanismo por el que un cambio de bitrate deshacía un preset."""
    _stream(panel, "BitRate").setValue(8000)
    capture, streams, _ = panel._collect_changes()
    assert capture == {}
    assert streams == {1: {"BitRate": 8000}}


def test_el_balance_de_blancos_se_reempaqueta_entero(panel):
    panel.wb_mode.select(1)
    panel.wb_red.setValue(200)
    capture, _, _ = panel._collect_changes()
    assert capture[catalog.WB_ATTR] == catalog.pack_wb(1, 200, 128, 128)


# ---------- dependencias declaradas por el firmware ----------


def test_los_controles_dependientes_nacen_deshabilitados(panel):
    """Con la obturación en Automático el firmware ignora la velocidad."""
    assert not panel._capture_widgets["shutter_speed_day"].isEnabled()
    assert not panel._capture_widgets["WDRValue"].isEnabled()


def test_al_habilitar_el_maestro_se_habilita_el_dependiente(panel):
    panel._capture_widgets["shutter_mode"].select(1)
    assert panel._capture_widgets["shutter_speed_day"].isEnabled()


def test_un_flujo_apagado_se_ve_apagado(panel):
    """El flujo 2 viene con Enable=0: sus campos no deben parecer editables."""
    assert not _stream(panel, "BitRate", stream=2).isEnabled()
    assert _stream(panel, "Enable", stream=2).isEnabled(), "la casilla sigue accesible"
    _stream(panel, "Enable", stream=2).setChecked(True)
    assert _stream(panel, "BitRate", stream=2).isEnabled()


def test_encender_un_flujo_es_un_cambio_que_se_envia(panel):
    _stream(panel, "Enable", stream=2).setChecked(True)
    _, streams, _ = panel._collect_changes()
    assert streams == {2: {"Enable": "1"}}


def test_un_control_deshabilitado_no_se_envia(panel):
    """Mandar un valor que el firmware descartaría solo genera ruido."""
    panel._capture_widgets["WDRValue"].setValue(200)
    capture, _, _ = panel._collect_changes()
    assert "WDRValue" not in capture


# ---------- reinicio del vídeo ----------


def test_cambiar_el_brillo_no_reinicia_el_video(panel):
    from ufocam.ui.settings_panel import _restart_needed

    assert not _restart_needed({})


def test_cambiar_la_resolucion_si_reinicia_el_video(panel):
    from ufocam.ui.settings_panel import _restart_needed

    assert _restart_needed({"Resolution": "1080P"})


# ---------- el teclado del PTZ ----------


def test_ningun_control_roba_el_foco_del_teclado(panel):
    """Con foco, un spin se come las flechas y +/−, que son del PTZ."""
    from PySide6.QtCore import Qt

    for widget in panel._interactive:
        assert widget.focusPolicy() == Qt.FocusPolicy.NoFocus, widget


# ---------- ocupado ----------


def test_estar_ocupado_bloquea_los_campos_no_solo_los_botones(panel):
    panel._set_busy(True)
    assert not _stream(panel, "BitRate").isEnabled()
    assert not panel._capture_widgets["Brightness"].isEnabled()
    assert not panel.apply_btn.isEnabled()


def test_recargar_sigue_disponible_tras_un_fallo_de_lectura(panel):
    """Si no, unos combos vacíos dejaban el panel inservible para siempre."""
    panel._on_load_error("sin respuesta")
    assert panel.reload_btn.isEnabled()


# ---------- cambio de cámara ----------


def test_set_camera_reapunta_los_clientes(panel, monkeypatch):
    monkeypatch.setattr(panel, "load_from_camera", lambda: None)
    nuevo_onvif = AsecamOnvif("10.0.0.2")
    nuevo_video = VideoConfig("10.0.0.2", "admin", "test-password")
    panel.set_camera(nuevo_onvif, nuevo_video)
    assert panel._onvif is nuevo_onvif
    assert panel._video is nuevo_video


# ---------- empaquetado del balance de blancos ----------


def test_wb_ida_y_vuelta():
    assert catalog.unpack_wb(8421504) == (0, 128, 128, 128)
    assert catalog.pack_wb(1, 10, 20, 30) == 0x010A141E
    assert catalog.unpack_wb(catalog.pack_wb(1, 10, 20, 30)) == (1, 10, 20, 30)


def test_choicebox_select_devuelve_false_si_no_existe(qt_app):
    combo = ChoiceBox((("a", 1), ("b", 2)))
    assert combo.select(1)
    assert not combo.select(99)
    assert combo.current_value() == 1, "un valor inexistente no debe mover la selección"
