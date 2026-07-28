"""Medición de la cadencia real de un stream RTSP con ffprobe.

La fuente de verdad del proyecto: el firmware acepta valores que luego no
entrega (p. ej. 2592×1944 acepta 30 fps y entrega ~25). Tras cada cambio de
encoder hay que medir, no confiar en lo aceptado.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass


@dataclass
class StreamMeasurement:
    codec: str | None
    width: int | None
    height: int | None
    fps: float | None
    frame_interval_ms: float | None
    packets_seen: int


def measure_stream(
    url: str,
    transport: str = "tcp",
    packets: int = 80,
    timeout_s: float = 40.0,
) -> StreamMeasurement | None:
    """Devuelve None si ffprobe no conectó dentro del timeout."""
    cmd = [
        "ffprobe", "-v", "error", "-rtsp_transport", transport, "-i", url,
        "-select_streams", "v:0",
        "-show_entries", "packet=pts_time:stream=codec_name,width,height",
        "-of", "csv=p=1", "-read_intervals", f"%+#{packets}",
    ]
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout_s, check=False
        ).stdout
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None

    pts: list[float] = []
    codec = width = height = None
    for line in out.splitlines():
        fields = line.split(",")
        if fields[0] == "packet" and len(fields) > 1 and fields[1] not in ("N/A", ""):
            pts.append(float(fields[1]))
        elif fields[0] == "stream" and len(fields) >= 4:
            codec = fields[1]
            width, height = int(fields[2]), int(fields[3])

    deltas = [b - a for a, b in zip(pts, pts[1:]) if b > a]
    span = sum(deltas)
    return StreamMeasurement(
        codec=codec,
        width=width,
        height=height,
        fps=round(len(deltas) / span, 2) if span else None,
        frame_interval_ms=round(1000 * span / len(deltas), 1) if deltas else None,
        packets_seen=len(pts),
    )
