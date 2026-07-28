"""Pipeline RTSP → decodificador FFmpeg (PyAV) → buzón de último frame.

Diseño de latencia mínima (docs/INVESTIGACION_CAMARA.md §12):
- Sin jitter buffer: fflags=nobuffer, flags=low_delay.
- Buzón de UN frame (no cola): si la GUI va lenta, los frames viejos se
  descartan solos. La latencia nunca se acumula.
- Reconexión con backoff exponencial y watchdog de frames.
- El transporte por defecto es TCP: este firmware arranca las sesiones TCP en
  un I-frame (§4); por UDP se entra a mitad de GOP.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass

import av
import numpy as np


@dataclass
class VideoFrame:
    rgb: np.ndarray          # HxWx3 uint8
    arrived_monotonic: float


def _friendly_error(exc: Exception) -> str:
    """Traduce los errores típicos de conexión a un mensaje accionable."""
    raw = str(exc)
    low = raw.lower()
    if "401" in raw or "unauthorized" in low:
        return "Credenciales RTSP rechazadas (401) — revisa ASECAM_PASSWORD en .env"
    if "connection refused" in low:
        return "La cámara rechaza el puerto RTSP — ¿IP/puerto correctos?"
    if "timed out" in low or "timeout" in low:
        return "Sin respuesta de la cámara — ¿IP correcta? ¿misma red?"
    if "no route to host" in low or "unreachable" in low:
        return "Cámara inalcanzable — revisa la red/IP"
    if "404" in raw or "not found" in low:
        return "Ruta RTSP inexistente — ¿/stream0?"
    return raw[:200]


@dataclass
class PipelineStats:
    connected: bool = False
    codec: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    frame_interval_ms: float = 0.0
    frames_decoded: int = 0
    reconnects: int = 0
    last_error: str = ""
    transport: str = "tcp"


class VideoPipeline:
    """Hilo lector/decodificador. Thread-safe: latest() desde cualquier hilo."""

    def __init__(self, url: str, transport: str = "tcp", on_event=None):
        self._url = url
        self._transport = transport
        self._on_event = on_event or (lambda kind, detail="": None)
        self._latest: VideoFrame | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._relaunch_lock = threading.Lock()
        self._arrivals: deque[float] = deque(maxlen=90)
        self.stats = PipelineStats(transport=transport)

    # ---------- API pública ----------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="video-pipeline", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 8.0) -> None:
        """Bloquea hasta que el hilo lector muera. No llamar desde el hilo GUI.

        El lector puede estar dentro de `container.decode()` con 6 s de timeout,
        así que la espera es real. Para cerrar la ventana basta un timeout corto:
        el hilo es daemon y se lo lleva el proceso.
        """
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
            self._thread = None

    def restart(self, url: str | None = None, transport: str | None = None) -> None:
        """Reconecta sin bloquear al que llama.

        Antes esto hacía stop() —y por tanto join(8)— en el hilo GUI: la ventana
        se congelaba varios segundos después de cada «Aplicar», de cada preset y
        de cada cambio de cámara, justo cuando la cámara reinicia su encoder y el
        lector está atascado esperando datos.
        """
        if url:
            self._url = url
        if transport:
            self._transport = transport
            self.stats.transport = transport
        previous = self._thread
        self._thread = None
        self._stop.set()
        threading.Thread(
            target=self._relaunch, args=(previous,), name="video-restart", daemon=True
        ).start()

    def _relaunch(self, previous: threading.Thread | None) -> None:
        """Espera al lector anterior antes de levantar el nuevo.

        El relevo tiene que ser secuencial: `start()` limpia el evento de parada,
        y hacerlo con el hilo viejo todavía vivo dejaría dos lectores compitiendo
        por el mismo buzón de frames.
        """
        with self._relaunch_lock:
            if previous:
                previous.join(timeout=8)
            self.start()

    def latest(self) -> VideoFrame | None:
        with self._lock:
            return self._latest

    # ---------- hilo lector ----------

    def _run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self._read_stream()
                backoff = 1.0
            except Exception as exc:
                self.stats.connected = False
                self.stats.last_error = _friendly_error(exc)
                self._on_event("error", self.stats.last_error)
            if self._stop.is_set():
                break
            self.stats.reconnects += 1
            self._on_event("reconnecting", f"en {backoff:.0f}s")
            if self._stop.wait(backoff):
                break
            backoff = min(backoff * 2, 10.0)
        self.stats.connected = False

    def _read_stream(self) -> None:
        # Sin fflags=nobuffer a propósito: descartaría los paquetes ya
        # consumidos por find_stream_info (incluido el IDR inicial) y el
        # primer frame tardaría un GOP entero (medido: 7.7 s vs 1.0 s).
        # El buzón de último frame ya impide que el buffering acumule latencia.
        options = {
            "rtsp_transport": self._transport,
            "flags": "low_delay",
            "max_delay": "200000",
            "probesize": "500000",
            "analyzeduration": "500000",
        }
        container = av.open(self._url, options=options, timeout=(6.0, 6.0))
        try:
            stream = container.streams.video[0]
            stream.thread_type = "AUTO"  # 4K HEVC por software necesita hilos
            ctx = stream.codec_context
            self.stats.codec = ctx.name
            self.stats.width = ctx.width
            self.stats.height = ctx.height
            self.stats.connected = True
            self._arrivals.clear()
            self._on_event("connected", f"{ctx.name} {ctx.width}x{ctx.height}")

            for frame in container.decode(stream):
                if self._stop.is_set():
                    return
                now = time.monotonic()
                rgb = frame.to_ndarray(format="rgb24")
                with self._lock:
                    self._latest = VideoFrame(rgb=rgb, arrived_monotonic=now)
                self._update_stats(now)
        finally:
            container.close()

    def _update_stats(self, now: float) -> None:
        self.stats.frames_decoded += 1
        self._arrivals.append(now)
        if len(self._arrivals) >= 2:
            span = self._arrivals[-1] - self._arrivals[0]
            if span > 0:
                self.stats.fps = round((len(self._arrivals) - 1) / span, 1)
                self.stats.frame_interval_ms = round(1000 * span / (len(self._arrivals) - 1), 1)
