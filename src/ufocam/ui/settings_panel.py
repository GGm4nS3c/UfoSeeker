"""Panel de ajustes: todo lo que ofrece el web UI de la cámara, en pestañas.

Decisiones que explican la forma de este archivo:

**El codificador va por el API propietario, no por ONVIF.** ONVIF solo alcanza
códec/resolución/fps/GOP, reporta `BitrateLimit=0` para el flujo principal (lo que
hacía que el panel enseñara un bitrate falso) y no conoce H265+, el control de QP,
el CBR/VBR ni los flujos secundarios. El documento `<Video>` trae todo eso y además
`<CodeList>`, la tabla de límites reales por códec y resolución — de ahí salen los
topes de las barras, en vez de inventarlos.

**Se escribe solo lo que el usuario cambió.** Al cargar se guarda una foto de lo que
dice la cámara y al aplicar se mandan únicamente las diferencias. Así tocar el
bitrate no reescribe de paso la exposición (que es como el panel deshacía en
silencio lo que dejaban los presets).

**La exposición tiene dos caminos y no se pisan.** La obturación propietaria llega
a 10 ms, que es donde para el web; ONVIF acepta hasta 100 ms. Cada uno vive en su
sitio y solo se envía si se ha tocado.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ufocam.camera import catalog
from ufocam.camera.catalog import CHOICE, TIME, Control
from ufocam.camera.onvif_client import AsecamOnvif
from ufocam.camera.video_config import (
    DAY_MODE,
    MAIN_STREAM,
    NIGHT_MODE,
    StreamCapability,
    VideoConfig,
    parse_advanced,
    parse_capabilities,
    parse_capture,
    parse_stream,
)
from ufocam.services import presets as presets_mod
from ufocam.services.worker import run_async
from ufocam.ui.controls import BoundedSlider, ChoiceBox, TimeField

_STREAMS = (
    (1, "Flujo principal", "El que ve la aplicación. Desactivarlo deja la ventana en negro."),
    (2, "Subflujo", "Segunda copia a baja resolución. Consume CPU del encoder."),
    (3, "Tercer flujo", "Tercera copia. Solo útil si otro programa la consume."),
)

_CODEC_HINTS = {
    "H265+": "Códec inteligente: baja el bitrate en zonas estáticas. Para un cielo "
             "casi inmóvil puede borrar justo los puntos débiles que buscamos.",
    "H265": "Buena compresión y el que usa la cámara de fábrica.",
    "H264": "Menos eficiente, más compatible.",
}

_RATE_CONTROL = (("VBR (el bitrate es un techo)", "VBR"), ("CBR (bitrate fijo)", "CBR"))
_PROFILES = (("High", 0), ("Main", 1), ("Baseline", 2))
_EXPOSURE_MODES = (("Manual", "MANUAL"), ("Automática (techo de 100 ms)", "AUTO"))


@dataclass
class AppliedSummary:
    """Lo que se le cuenta a la ventana principal después de aplicar."""

    codec: str
    width: int
    height: int
    fps_limit: int
    gov_length: int
    restart_video: bool


class SettingsPanel(QWidget):
    applied = Signal(object, list)   # (AppliedSummary, advertencias)
    status = Signal(str)

    def __init__(
        self,
        onvif: AsecamOnvif,
        video: VideoConfig,
        encoder_token: str,
        source_token: str,
        parent=None,
    ):
        super().__init__(parent)
        self._onvif = onvif
        self._video = video
        self._encoder_token = encoder_token
        self._source_token = source_token

        self._caps: list[StreamCapability] = []
        self._capture_snapshot: dict[str, str] = {}
        self._stream_snapshot: dict[int, dict[str, str]] = {}
        self._advanced_snapshot: dict[str, str] = {}
        self._exposure_snapshot: tuple[str, int] | None = None
        self._loaded = False

        self._capture_widgets: dict[str, QWidget] = {}
        self._stream_widgets: dict[int, dict[str, QWidget]] = {}
        self._interactive: list[QWidget] = []

        layout = QVBoxLayout(self)
        layout.addWidget(self._build_presets())
        self._tabs = QTabWidget()
        self._tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._tabs.addTab(self._scrolled(self._build_encoder_tab()), "Codificador")
        for group in catalog.GROUPS:
            self._tabs.addTab(self._scrolled(self._build_capture_tab(group)), group.title)
        layout.addWidget(self._tabs)

        self.apply_btn = QPushButton("Aplicar configuración")
        self.apply_btn.setToolTip("Envía solo los valores que hayas cambiado")
        self.apply_btn.clicked.connect(self._apply_custom)
        self.reload_btn = QPushButton("↻ Recargar de la cámara")
        self.reload_btn.clicked.connect(self.load_from_camera)
        buttons = QHBoxLayout()
        buttons.addWidget(self.apply_btn, 2)
        buttons.addWidget(self.reload_btn, 1)
        layout.addLayout(buttons)
        for btn in (self.apply_btn, self.reload_btn):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._interactive.append(btn)

        self._set_enabled_until_loaded(False)

    # ---------- construcción ----------

    def _scrolled(self, widget: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidget(widget)
        area.setWidgetResizable(True)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return area

    def _build_presets(self) -> QGroupBox:
        box = QGroupBox("Presets y día/noche")
        lay = QVBoxLayout(box)
        row = QHBoxLayout()
        for preset in presets_mod.PRESETS.values():
            btn = QPushButton(preset.label)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _=False, p=preset: self._apply_preset(p))
            row.addWidget(btn)
            self._interactive.append(btn)
        lay.addLayout(row)

        forced = QHBoxLayout()
        for text, mode in (("☀ Forzar día", DAY_MODE), ("🌙 Forzar noche", NIGHT_MODE)):
            btn = QPushButton(text)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setToolTip("Solo obedece con el IR-cut en modo Manual")
            btn.clicked.connect(lambda _=False, m=mode: self._force_day_night(m))
            forced.addWidget(btn)
            self._interactive.append(btn)
        lay.addLayout(forced)
        return box

    def _build_encoder_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        for stream, title, hint in _STREAMS:
            lay.addWidget(self._build_stream_box(stream, title, hint))

        advanced = QGroupBox("Avanzado")
        form = QFormLayout(advanced)
        self.profile = ChoiceBox(_PROFILES)
        self.profile.setToolTip(
            "Perfil de codificación compartido por los tres flujos. "
            "High comprime mejor; Baseline es el más compatible."
        )
        self._interactive.append(self.profile)
        form.addRow("Perfil H264/H265", self.profile)
        lay.addWidget(advanced)
        lay.addStretch(1)
        return page

    def _build_stream_box(self, stream: int, title: str, hint: str) -> QGroupBox:
        box = QGroupBox(title)
        box.setToolTip(hint)
        form = QFormLayout(box)
        w: dict[str, QWidget] = {}

        w["Enable"] = QCheckBox("Flujo activo")
        w["Enable"].setFocusPolicy(Qt.FocusPolicy.NoFocus)
        w["Enable"].setToolTip(hint)
        form.addRow(w["Enable"])

        w["EncodeFormat"] = ChoiceBox()
        w["Resolution"] = ChoiceBox()
        w["FrameRate"] = BoundedSlider(1, 60, " fps")
        w["BitRateControl"] = ChoiceBox(_RATE_CONTROL)
        w["BitRate"] = BoundedSlider(64, 12288, " kbps")
        w["Initquant"] = BoundedSlider(1, 200, " frames")
        w["Initquant"].setToolTip(
            "GOP: cada cuántos cuadros se manda uno completo. Corto = reconexión y "
            "búsqueda más rápidas y menos arrastre de errores; largo = menos bitrate."
        )
        form.addRow("Códec", w["EncodeFormat"])
        form.addRow("Resolución", w["Resolution"])
        form.addRow("FPS", w["FrameRate"])
        form.addRow("Control de tasa", w["BitRateControl"])
        form.addRow("Bitrate", w["BitRate"])
        form.addRow("GOP", w["Initquant"])

        w["qp_enable"] = ChoiceBox((("Automático", 0), ("Manual", 1)))
        w["qp_min"] = BoundedSlider(0, 51)
        w["qp_max"] = BoundedSlider(0, 51)
        w["qp_min"].setToolTip(
            "Cuantizador mínimo: cuanto más bajo, menos destruye la compresión. "
            "Es el control fino para conservar puntos débiles."
        )
        form.addRow("Cuantizador (QP)", w["qp_enable"])
        form.addRow("QP mínimo", w["qp_min"])
        form.addRow("QP máximo", w["qp_max"])

        w["EncodeFormat"].currentIndexChanged.connect(
            lambda _=0, s=stream: self._stream_shape_changed(s, keep_resolution=True)
        )
        w["Resolution"].currentIndexChanged.connect(
            lambda _=0, s=stream: self._stream_limits_changed(s)
        )
        w["qp_enable"].currentIndexChanged.connect(
            lambda _=0, s=stream: self._refresh_qp_enabled(s)
        )
        w["Enable"].toggled.connect(lambda _=False, s=stream: self._refresh_stream_enabled(s))

        self._stream_widgets[stream] = w
        self._interactive.extend(w.values())
        return box

    def _build_capture_tab(self, group: catalog.Group) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        for control in group.controls:
            widget = self._build_capture_widget(control)
            if control.tooltip:
                widget.setToolTip(control.tooltip)
            self._capture_widgets[control.attr] = widget
            self._interactive.append(widget)
            form.addRow(control.label, widget)
        if group is catalog.IMAGEN:
            self._add_white_balance(form)
        if group is catalog.EXPOSICION:
            self._add_onvif_exposure(form)
        return page

    def _build_capture_widget(self, control: Control) -> QWidget:
        if control.kind == CHOICE:
            widget = ChoiceBox(control.choices)
        elif control.kind == TIME:
            widget = TimeField()
        else:
            widget = BoundedSlider(control.minimum, control.maximum)
        if control.depends:
            source = control.depends[0]
            master = self._capture_widgets.get(source)
            if isinstance(master, ChoiceBox):
                master.currentIndexChanged.connect(self._refresh_dependencies)
        return widget

    def _add_white_balance(self, form: QFormLayout) -> None:
        """`WB_RGB` empaqueta modo y tres ganancias en un entero; aquí se desglosa."""
        self.wb_mode = ChoiceBox((("Automático", 0), ("Ganancias manuales", 1)))
        self.wb_red = BoundedSlider(0, 255)
        self.wb_green = BoundedSlider(0, 255)
        self.wb_blue = BoundedSlider(0, 255)
        self.wb_mode.currentIndexChanged.connect(self._refresh_dependencies)
        form.addRow("Balance de blancos", self.wb_mode)
        form.addRow("Ganancia rojo", self.wb_red)
        form.addRow("Ganancia verde", self.wb_green)
        form.addRow("Ganancia azul", self.wb_blue)
        self._interactive.extend([self.wb_mode, self.wb_red, self.wb_green, self.wb_blue])

    def _add_onvif_exposure(self, form: QFormLayout) -> None:
        """El camino ONVIF, que llega más lejos que el obturador del web."""
        self.exp_mode = ChoiceBox(_EXPOSURE_MODES)
        self.exp_value = BoundedSlider(100, 100_000, " µs")
        self.exp_value.setToolTip(
            "Exposición por ONVIF, hasta 100 ms. Es el techo real del firmware y el "
            "que manda en los fps: a 100 ms no se pueden superar 10 fps."
        )
        self.exp_hint = QLabel("")
        self.exp_value.valueChanged.connect(self._exposure_hint)
        self.exp_mode.currentIndexChanged.connect(self._refresh_dependencies)
        form.addRow(QLabel("— Exposición por ONVIF (alternativa al obturador) —"))
        form.addRow("Modo de exposición", self.exp_mode)
        form.addRow("Exposición ONVIF", self.exp_value)
        form.addRow("", self.exp_hint)
        self._interactive.extend([self.exp_mode, self.exp_value])
        self._exposure_hint(self.exp_value.value())

    # ---------- estado de la interfaz ----------

    def _set_enabled_until_loaded(self, enabled: bool) -> None:
        for widget in self._interactive:
            widget.setEnabled(enabled)
        self.reload_btn.setEnabled(True)   # siempre debe poder reintentarse

    def _set_busy(self, busy: bool) -> None:
        """Bloquea TODO, no solo los botones.

        Si los campos siguen editables durante los segundos que tarda la cámara,
        lo que el usuario teclee mientras tanto se pierde al llegar la respuesta.
        """
        for widget in self._interactive:
            widget.setEnabled(not busy)
        if not busy and not self._loaded:
            self._set_enabled_until_loaded(False)
        if busy:
            self.reload_btn.setEnabled(False)
        else:
            self.reload_btn.setEnabled(True)

    def _refresh_dependencies(self) -> None:
        """Aplica las reglas `depends` del catálogo: gris = el firmware lo ignoraría."""
        for group in catalog.GROUPS:
            for control in group.controls:
                if not control.depends:
                    continue
                widget = self._capture_widgets.get(control.attr)
                master = self._capture_widgets.get(control.depends[0])
                if widget is None or not isinstance(master, ChoiceBox):
                    continue
                widget.setEnabled(master.current_value() in control.depends[1])
        manual_wb = getattr(self, "wb_mode", None)
        if manual_wb is not None:
            enabled = manual_wb.current_value() == 1
            for slider in (self.wb_red, self.wb_green, self.wb_blue):
                slider.setEnabled(enabled)
        exp_mode = getattr(self, "exp_mode", None)
        if exp_mode is not None:
            self.exp_value.setEnabled(exp_mode.current_value() == "MANUAL")

    def _refresh_qp_enabled(self, stream: int) -> None:
        w = self._stream_widgets[stream]
        manual = w["qp_enable"].current_value() == 1
        w["qp_min"].setEnabled(manual)
        w["qp_max"].setEnabled(manual)

    def _refresh_stream_enabled(self, stream: int) -> None:
        """Un flujo apagado se ve apagado.

        La casilla se leía al aplicar pero no cambiaba nada en pantalla: los tres
        recuadros se veían idénticos aunque la cámara solo estuviera emitiendo uno.
        """
        if stream not in self._stream_snapshot:
            return   # flujo que la cámara no declara: ya lo apagó _disable_stream
        w = self._stream_widgets[stream]
        active = w["Enable"].isChecked()
        for key, widget in w.items():
            if key != "Enable":
                widget.setEnabled(active)
        if active:
            self._refresh_qp_enabled(stream)

    def _exposure_hint(self, us: int) -> None:
        max_fps = min(60, int(1_000_000 / us)) if us else 60
        self.exp_hint.setText(f"≈ fps máximo que permite esta exposición: {max_fps}")

    # ---------- límites que dependen del códec y la resolución ----------

    def _capabilities_for(self, stream: int, codec: str) -> list[StreamCapability]:
        return [c for c in self._caps if c.stream == stream and c.codec == codec]

    def _stream_shape_changed(self, stream: int, keep_resolution: bool) -> None:
        """Repuebla las resoluciones que admite el códec elegido."""
        w = self._stream_widgets[stream]
        codec = w["EncodeFormat"].current_value()
        if codec is None:
            return
        options = self._capabilities_for(stream, codec)
        held = w["Resolution"].current_value() if keep_resolution else None
        w["Resolution"].blockSignals(True)
        w["Resolution"].set_choices([(c.resolution, c.resolution) for c in options])
        if held is not None:
            w["Resolution"].select(held)
        w["Resolution"].blockSignals(False)
        self._stream_limits_changed(stream)

    def _stream_limits_changed(self, stream: int) -> None:
        """Ajusta los topes de fps y bitrate a la fila de `<CodeList>` que toque."""
        w = self._stream_widgets[stream]
        codec = w["EncodeFormat"].current_value()
        resolution = w["Resolution"].current_value()
        cap = next(
            (c for c in self._capabilities_for(stream, codec) if c.resolution == resolution),
            None,
        )
        if cap is None:
            return
        # Aquí sí hay que recortar: el límite es de la cámara y no se puede ensanchar.
        # Pero se dice. Un número que baja solo al cambiar de resolución, sin aviso,
        # es lo que hacía pensar que el panel se había «bugeado».
        movidos = []
        for widget, low, high, unidad in (
            (w["FrameRate"], cap.fps_min, cap.fps_max, "fps"),
            (w["BitRate"], cap.bitrate_min, cap.bitrate_max, "kbps"),
        ):
            antes = widget.value()
            widget.set_range(low, high)
            ahora = min(max(antes, low), high)
            widget.setValue(ahora)
            if ahora != antes:
                movidos.append(f"{unidad} {antes}→{ahora} (máx. {high})")
        if movidos:
            self.status.emit(
                f"{codec} {resolution} no admite lo anterior: " + ", ".join(movidos)
            )
        w["BitRate"].setToolTip(
            f"{cap.bitrate_min}–{cap.bitrate_max} kbps para {codec} {resolution} "
            f"(la cámara recomienda {cap.bitrate_default}). "
            + _CODEC_HINTS.get(codec, "")
        )

    # ---------- carga ----------

    def set_camera(self, onvif: AsecamOnvif, video: VideoConfig) -> None:
        """Reapunta el panel a otra cámara.

        Sin esto, cambiar de cámara dejaba el panel escribiendo en la anterior:
        el vídeo era el nuevo y la configuración se aplicaba al dispositivo viejo.
        """
        self._onvif = onvif
        self._video = video
        self._loaded = False
        self._set_enabled_until_loaded(False)
        self.load_from_camera()

    def load_from_camera(self) -> None:
        self.status.emit("Leyendo configuración de la cámara…")
        self._set_busy(True)

        def work():
            document = self._video.read_document()
            try:
                exposure = self._onvif.get_exposure(self._source_token)
            except Exception:
                exposure = None   # sin ONVIF el resto del panel sigue siendo utilizable
            return document, exposure

        run_async(work, self._on_loaded, self._on_load_error)

    def _on_loaded(self, result) -> None:
        document, exposure = result
        warnings: list[str] = []
        self._caps = parse_capabilities(document)
        self._capture_snapshot = parse_capture(document)
        self._advanced_snapshot = parse_advanced(document)
        self._stream_snapshot = {}

        for stream, _, _ in _STREAMS:
            try:
                attrs = parse_stream(document, stream)
            except Exception:
                self._disable_stream(stream)
                continue
            self._stream_snapshot[stream] = attrs
            warnings += self._load_stream(stream, attrs)

        warnings += self._load_capture(self._capture_snapshot)
        warnings += self._load_advanced(self._advanced_snapshot)
        self._load_exposure(exposure)

        self._loaded = True
        self._set_busy(False)
        self._refresh_dependencies()
        for stream in self._stream_snapshot:
            self._refresh_stream_enabled(stream)
        if warnings:
            self.status.emit("Configuración cargada — ⚠ " + "; ".join(warnings[:3]))
        else:
            self.status.emit("Configuración cargada desde la cámara")

    def _disable_stream(self, stream: int) -> None:
        """Un flujo que la cámara no declara no debe poder editarse."""
        for widget in self._stream_widgets[stream].values():
            widget.setEnabled(False)
            if widget in self._interactive:
                self._interactive.remove(widget)

    def _load_stream(self, stream: int, attrs: dict[str, str]) -> list[str]:
        w = self._stream_widgets[stream]
        warnings: list[str] = []
        codecs = sorted({c.codec for c in self._caps if c.stream == stream})
        w["EncodeFormat"].blockSignals(True)
        w["EncodeFormat"].set_choices([(c, c) for c in codecs])
        note = w["EncodeFormat"].adopt(attrs.get("EncodeFormat"), f"códec del flujo {stream}")
        w["EncodeFormat"].blockSignals(False)
        if note:
            warnings.append(note)
        self._stream_shape_changed(stream, keep_resolution=False)

        note = w["Resolution"].adopt(attrs.get("Resolution"), f"resolución del flujo {stream}")
        if note:
            warnings.append(note)
        self._stream_limits_changed(stream)

        w["Enable"].setChecked(attrs.get("Enable", "1") != "0")
        for key, label in (
            ("FrameRate", f"fps del flujo {stream}"),
            ("BitRate", f"bitrate del flujo {stream}"),
            ("Initquant", f"GOP del flujo {stream}"),
            ("qp_min", f"QP mínimo del flujo {stream}"),
            ("qp_max", f"QP máximo del flujo {stream}"),
        ):
            note = _adopt_int(w[key], attrs.get(key), label)
            if note:
                warnings.append(note)

        rate = attrs.get("BitRateControl", "VBR")
        rate = "VBR" if rate == "CVBR" else rate   # el firmware usa los dos nombres
        note = w["BitRateControl"].adopt(rate, f"control de tasa del flujo {stream}")
        if note:
            warnings.append(note)
        note = _adopt_int(w["qp_enable"], attrs.get("qp_enable"), f"QP del flujo {stream}")
        if note:
            warnings.append(note)
        return warnings

    def _load_capture(self, attrs: dict[str, str]) -> list[str]:
        warnings: list[str] = []
        for group in catalog.GROUPS:
            for control in group.controls:
                widget = self._capture_widgets[control.attr]
                raw = attrs.get(control.attr)
                if raw is None:
                    widget.setEnabled(False)
                    widget.setToolTip("Esta cámara no expone este control")
                    continue
                note = (
                    widget.adopt(raw, control.label)
                    if control.kind == TIME
                    else _adopt_int(widget, raw, control.label)
                )
                if note:
                    warnings.append(note)
        raw_wb = attrs.get(catalog.WB_ATTR)
        if raw_wb is not None:
            mode, red, green, blue = catalog.unpack_wb(int(raw_wb))
            self.wb_mode.adopt(1 if mode else 0)
            self.wb_red.setValue(red)
            self.wb_green.setValue(green)
            self.wb_blue.setValue(blue)
        return warnings

    def _load_advanced(self, attrs: dict[str, str]) -> list[str]:
        note = _adopt_int(self.profile, attrs.get("EncodeProfile"), "perfil")
        return [note] if note else []

    def _load_exposure(self, exposure) -> None:
        """Antes esto no se leía nunca y cada «Aplicar» reescribía MANUAL 2000 µs."""
        if exposure is None:
            self.exp_mode.setEnabled(False)
            self.exp_value.setEnabled(False)
            self.exp_mode.setToolTip("ONVIF no respondió: exposición no disponible")
            self._exposure_snapshot = None
            return
        mode = "MANUAL" if str(exposure.mode).upper().startswith("MANUAL") else "AUTO"
        micros = int(getattr(exposure, "exposure_time_us", 0) or 0)
        self.exp_mode.adopt(mode)
        if micros:
            self.exp_value.adopt(micros, "exposición ONVIF")
        self._exposure_snapshot = (mode, self.exp_value.value())

    def _on_load_error(self, err: str) -> None:
        self._loaded = False
        self._set_busy(False)
        self._set_enabled_until_loaded(False)
        detail = err.splitlines()[-1] if err else err
        self.status.emit(f"No se pudo leer la cámara: {detail} — usa «↻ Recargar»")

    # ---------- aplicar ----------

    def _collect_changes(self):
        """Diferencias contra lo último leído. Lo no tocado no se manda."""
        capture: dict[str, object] = {}
        for group in catalog.GROUPS:
            for control in group.controls:
                widget = self._capture_widgets[control.attr]
                if not widget.isEnabled() or control.attr not in self._capture_snapshot:
                    continue
                value = _widget_value(widget)
                if str(value) != self._capture_snapshot[control.attr]:
                    capture[control.attr] = value
        if catalog.WB_ATTR in self._capture_snapshot:
            packed = catalog.pack_wb(
                self.wb_mode.current_value(),
                self.wb_red.value(), self.wb_green.value(), self.wb_blue.value(),
            )
            if str(packed) != self._capture_snapshot[catalog.WB_ATTR]:
                capture[catalog.WB_ATTR] = packed

        streams: dict[int, dict[str, object]] = {}
        for stream, attrs in self._stream_snapshot.items():
            w = self._stream_widgets[stream]
            changes: dict[str, object] = {}
            candidates = {
                "Enable": "1" if w["Enable"].isChecked() else "0",
                "EncodeFormat": w["EncodeFormat"].current_value(),
                "Resolution": w["Resolution"].current_value(),
                "FrameRate": w["FrameRate"].value(),
                "BitRateControl": w["BitRateControl"].current_value(),
                "BitRate": w["BitRate"].value(),
                "Initquant": w["Initquant"].value(),
                "qp_enable": w["qp_enable"].current_value(),
                "qp_min": w["qp_min"].value(),
                "qp_max": w["qp_max"].value(),
            }
            for key, value in candidates.items():
                if key in attrs and str(value) != attrs[key]:
                    changes[key] = value
            if changes:
                streams[stream] = changes

        advanced: dict[str, object] = {}
        if "EncodeProfile" in self._advanced_snapshot:
            value = self.profile.current_value()
            if str(value) != self._advanced_snapshot["EncodeProfile"]:
                advanced["EncodeProfile"] = value
        return capture, streams, advanced

    def _exposure_change(self) -> tuple[str, int] | None:
        if self._exposure_snapshot is None or not self.exp_mode.isEnabled():
            return None
        desired = (self.exp_mode.current_value(), self.exp_value.value())
        if desired[0] == "AUTO" and self._exposure_snapshot[0] == "AUTO":
            return None
        return desired if desired != self._exposure_snapshot else None

    def _apply_custom(self) -> None:
        if not self._loaded:
            self.status.emit("Todavía no hay configuración leída — usa «↻ Recargar»")
            return
        capture, streams, advanced = self._collect_changes()
        exposure = self._exposure_change()
        if not (capture or streams or advanced or exposure):
            self.status.emit("No hay nada que cambiar")
            return

        qp_warning = self._check_qp_order(streams)
        restart = _restart_needed(streams.get(MAIN_STREAM, {}))
        video, onvif, source = self._video, self._onvif, self._source_token
        self._set_busy(True)
        self.status.emit(
            "Aplicando… (la cámara reinicia el video, ~5 s)" if restart else "Aplicando…"
        )

        def work():
            video.write_all(capture=capture, streams=streams, advanced=advanced)
            if exposure:
                mode, micros = exposure
                if mode == "MANUAL":
                    onvif.set_manual_exposure(source, micros)
                else:
                    onvif.set_auto_exposure(source)
            return video.read_document()

        run_async(
            work,
            lambda doc: self._on_applied(doc, restart, qp_warning),
            self._on_apply_error,
        )

    def _check_qp_order(self, streams) -> list[str]:
        """El firmware no valida qp_min > qp_max: hay que decirlo antes de mandarlo."""
        warnings = []
        for stream in streams:
            w = self._stream_widgets[stream]
            if w["qp_enable"].current_value() == 1 and w["qp_min"].value() > w["qp_max"].value():
                warnings.append(f"flujo {stream}: QP mínimo mayor que el máximo")
        return warnings

    def _on_applied(self, document: str, restart: bool, warnings: list[str]) -> None:
        """Se recarga TODO desde la respuesta: el panel nunca contradice a la cámara."""
        solicitado = {
            key: _widget_value(self._stream_widgets[MAIN_STREAM][key])
            for key in ("EncodeFormat", "Resolution", "FrameRate", "BitRate", "Initquant")
        }
        self._on_loaded((document, None))
        self._reload_exposure_after_apply()

        # Comparar lo pedido con lo releído: este firmware acepta valores y luego
        # los ajusta por su cuenta, y callárselo es peor que el propio ajuste.
        main = self._stream_snapshot.get(MAIN_STREAM, {})
        for key, label in (
            ("EncodeFormat", "códec"), ("Resolution", "resolución"),
            ("FrameRate", "fps"), ("BitRate", "bitrate"), ("Initquant", "GOP"),
        ):
            if key in main and str(solicitado[key]) != main[key]:
                warnings.append(f"{label}: pediste {solicitado[key]}, quedó en {main[key]}")

        width, height = _parse_resolution(main.get("Resolution", ""))
        summary = AppliedSummary(
            codec=main.get("EncodeFormat", "?"),
            width=width, height=height,
            fps_limit=int(main.get("FrameRate", 0) or 0),
            gov_length=int(main.get("Initquant", 0) or 0),
            restart_video=restart,
        )
        self.applied.emit(summary, warnings)

    def _reload_exposure_after_apply(self) -> None:
        def work():
            return self._onvif.get_exposure(self._source_token)

        run_async(work, self._load_exposure, lambda _e: None)

    def _on_apply_error(self, err: str) -> None:
        self._set_busy(False)
        detail = err.splitlines()[-1] if err else err
        self.status.emit(f"Error al aplicar: {detail}")

    # ---------- presets y día/noche ----------

    def _apply_preset(self, preset) -> None:
        onvif, video = self._onvif, self._video
        encoder, source = self._encoder_token, self._source_token
        self._set_busy(True)
        self.status.emit(f"Aplicando {preset.label}… (la cámara reinicia el video, ~5 s)")

        def work():
            _cfg, warnings = presets_mod.apply_preset(onvif, video, preset, encoder, source)
            return video.read_document(), warnings

        run_async(
            work,
            lambda result: self._on_applied(result[0], True, list(result[1])),
            self._on_apply_error,
        )

    def _force_day_night(self, mode: str) -> None:
        video = self._video
        ircut = self._capture_widgets.get("IrcutMode")
        if isinstance(ircut, ChoiceBox) and ircut.current_value() != 3:
            self.status.emit("El IR-cut debe estar en «Manual» para forzar día/noche")
            return
        self._set_busy(True)

        def work():
            video.set_day_night(mode)
            return mode

        run_async(
            work,
            lambda m: (self._set_busy(False), self.status.emit(f"Forzado: {m}")),
            self._on_apply_error,
        )


# ---------- utilidades ----------


def _adopt_int(widget: QWidget, raw: str | None, label: str) -> str | None:
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError:
        return f"{label}: la cámara devuelve {raw!r}, que no es un número"
    return widget.adopt(value, label)


def _widget_value(widget: QWidget):
    if isinstance(widget, ChoiceBox):
        return widget.current_value()
    if isinstance(widget, TimeField):
        return widget.text_value()
    if isinstance(widget, QCheckBox):
        return "1" if widget.isChecked() else "0"
    return widget.value()


def _restart_needed(main_changes: dict) -> bool:
    """Solo estos cambios hacen que la cámara reinicie el stream."""
    return bool(
        {"EncodeFormat", "Resolution", "FrameRate", "Enable"} & set(main_changes)
    )


def _parse_resolution(text: str) -> tuple[int, int]:
    """`3840X2160` → (3840, 2160). Los alias tipo `1080P` no traen números."""
    parts = text.upper().split("X")
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return int(parts[0]), int(parts[1])
    return 0, 0
