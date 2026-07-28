"""Reglas anti-firmware que el cliente debe hacer cumplir (investigación §10)."""

import pytest

from ufocam.camera.onvif_client import AsecamOnvif, EncoderConfig
from ufocam.camera.soap import block, tag
from ufocam.services import presets


def _cfg(**kw) -> EncoderConfig:
    base = {
        "token": "VideoEncodeMain", "codec": "H265", "width": 1920, "height": 1080,
        "gov_length": 60, "fps_limit": 60, "bitrate_kbps": 4000, "quality": 50,
        "profile": "High",
    }
    base.update(kw)
    return EncoderConfig(**base)


def test_set_encoder_rejects_gov_below_fps():
    cam = AsecamOnvif("127.0.0.1")
    with pytest.raises(ValueError, match="GovLength"):
        cam.set_encoder(_cfg(gov_length=30, fps_limit=60))


def test_manual_exposure_range_enforced():
    cam = AsecamOnvif("127.0.0.1")
    with pytest.raises(ValueError):
        cam.set_manual_exposure("VideoSourceMain", 99)
    with pytest.raises(ValueError):
        cam.set_manual_exposure("VideoSourceMain", 200_000)


def test_ircut_mode_validated():
    cam = AsecamOnvif("127.0.0.1")
    with pytest.raises(ValueError):
        cam.set_ircut("VideoSourceMain", "PURPLE")


def test_presets_respect_gov_rule():
    for preset in presets.PRESETS.values():
        assert preset.gov >= preset.fps or preset.gov >= 1, preset.key
        # regla exacta del firmware: gov < fps se sustituye por 4×fps
        assert preset.gov >= preset.fps, f"{preset.key}: gov {preset.gov} < fps {preset.fps}"


def test_day_preset_exposure_allows_60fps():
    day = presets.PRESETS["day"]
    assert day.exposure_mode == "MANUAL"
    assert day.exposure_us is not None and day.exposure_us <= 16_666


def test_soap_helpers_parse_prefixed_xml():
    xml = "<trt2:Options><tt:Encoding>H265</tt:Encoding><tt:Range><tt:Min>10</tt:Min></tt:Range></trt2:Options>"
    assert tag(xml, "Encoding") == "H265"
    assert tag(block(xml, "Range"), "Min") == "10"
