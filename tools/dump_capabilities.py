#!/usr/bin/env python3
"""Vuelca a JSON el estado y capacidades reales de la cámara (herramienta §24
del handoff). Solo lecturas; no cambia nada. Mide además la cadencia real del
stream si ffprobe está disponible.

Uso:
    python tools/dump_capabilities.py [--json salida.json]
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ufocam.camera.onvif_client import AsecamOnvif
from ufocam.camera.probe import measure_stream
from ufocam.config import CameraSettings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path, help="ruta de salida JSON")
    parser.add_argument("--no-measure", action="store_true", help="omitir medición ffprobe")
    args = parser.parse_args()

    settings = CameraSettings()
    cam = AsecamOnvif(settings.host, settings.onvif_port)

    dump: dict = {"device": cam.device_information(), "profiles": []}
    for prof in cam.profiles():
        entry: dict = {"profile": dataclasses.asdict(prof)}
        if prof.encoder_token:
            entry["encoder"] = dataclasses.asdict(cam.get_encoder(prof.encoder_token))
        if prof.video_source_token:
            entry["exposure"] = dataclasses.asdict(cam.get_exposure(prof.video_source_token))
        try:
            entry["stream_uri"] = cam.stream_uri(prof.token)
        except Exception as exc:
            entry["stream_uri_error"] = str(exc)
        dump["profiles"].append(entry)

    if not args.no_measure and settings.password:
        m = measure_stream(settings.rtsp_url("/stream0"), settings.rtsp_transport)
        dump["stream0_measured"] = dataclasses.asdict(m) if m else None

    text = json.dumps(dump, indent=2, ensure_ascii=False)
    if args.json:
        args.json.write_text(text)
        print(f"guardado en {args.json}")
    else:
        print(text)


if __name__ == "__main__":
    main()
