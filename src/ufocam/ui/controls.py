"""Widgets acotados para el panel de ajustes.

Dos reglas que vienen de bugs reales, no de gusto estético:

1. **Nada de recortes mudos.** `QSpinBox.setValue()` y `QSlider.setValue()` recortan
   al rango sin avisar, así que un valor de la cámara fuera del rango anunciado se
   convertía en otro valor y la app acababa reescribiéndolo. Aquí el rango se
   ensancha para admitir lo que diga la cámara y se devuelve un aviso.

2. **Nada de robar el teclado.** El PTZ se maneja con flechas y +/−; un QSpinBox o
   un QComboBox con foco se los come. Todos los widgets nacen con `NoFocus`.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTime, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QSlider,
    QSpinBox,
    QTimeEdit,
    QWidget,
)


class BoundedSlider(QWidget):
    """Barra + casilla numérica sobre el mismo rango, sincronizadas.

    La barra es para explorar, la casilla para poner un valor exacto: la cámara
    anuncia rangos amplios (bitrate 512-12288) donde arrastrar a ciegas no sirve.
    """

    valueChanged = Signal(int)

    def __init__(self, minimum: int = 0, maximum: int = 255, suffix: str = "", parent=None):
        super().__init__(parent)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.spin = QSpinBox()
        self.spin.setSuffix(suffix)
        self.spin.setMinimumWidth(88)
        for w in (self.slider, self.spin):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_range(minimum, maximum)

        # blockSignals en el par evita el rebote infinito y, sobre todo, evita
        # emitir valueChanged con el valor a medio propagar.
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.slider, 1)
        row.addWidget(self.spin, 0)

    def _from_slider(self, value: int) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(value)
        self.spin.blockSignals(False)
        self.valueChanged.emit(value)

    def _from_spin(self, value: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.valueChanged.emit(value)

    # --- API ---

    def value(self) -> int:
        return self.spin.value()

    def setValue(self, value: int) -> None:
        self.slider.blockSignals(True)
        self.spin.blockSignals(True)
        self.slider.setValue(value)
        self.spin.setValue(value)
        self.slider.blockSignals(False)
        self.spin.blockSignals(False)

    def set_range(self, minimum: int, maximum: int) -> None:
        if maximum < minimum:
            minimum, maximum = maximum, minimum
        for w in (self.slider, self.spin):
            w.blockSignals(True)
            w.setRange(minimum, maximum)
            w.blockSignals(False)

    def range(self) -> tuple[int, int]:
        return self.slider.minimum(), self.slider.maximum()

    def adopt(self, value: int, label: str = "") -> str | None:
        """Coloca un valor venido de la cámara. Ensancha el rango si hace falta.

        Devuelve un aviso cuando el valor no cabía: significa que el rango que
        anuncia la cámara y el que usa de verdad no coinciden, y eso hay que
        contarlo en vez de falsear el número en pantalla.
        """
        low, high = self.range()
        warning = None
        if value < low or value > high:
            warning = (
                f"{label or 'valor'}: la cámara devuelve {value}, fuera del rango "
                f"anunciado {low}–{high}"
            )
            self.set_range(min(low, value), max(high, value))
        self.setValue(value)
        return warning


class ChoiceBox(QComboBox):
    """Desplegable que guarda el valor real en `userData`.

    Nunca se selecciona por texto: `setCurrentText` sobre un combo no editable es
    un no-op silencioso, y esa fue la causa de que el panel quedara medio vacío y
    el códec no se pudiera volver a elegir.
    """

    def __init__(self, choices=(), parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_choices(choices)

    def set_choices(self, choices) -> None:
        previous = self.current_value()
        self.blockSignals(True)
        self.clear()
        for label, value in choices:
            self.addItem(str(label), value)
        self.blockSignals(False)
        if previous is not None:
            self.select(previous)

    def current_value(self):
        return self.currentData()

    def select(self, value) -> bool:
        """Selecciona por valor. Devuelve False si el valor no está en la lista."""
        index = self.findData(value)
        if index < 0:
            return False
        self.setCurrentIndex(index)
        return True

    def adopt(self, value, label: str = "") -> str | None:
        """Como `select`, pero añade la opción desconocida en vez de ignorarla.

        Si la cámara está en un modo que su propia lista de opciones no menciona,
        lo honesto es enseñarlo, no dejar el desplegable apuntando a otra cosa.
        """
        if self.select(value):
            return None
        self.addItem(f"{value} (no listado)", value)
        self.setCurrentIndex(self.count() - 1)
        return f"{label or 'opción'}: la cámara devuelve {value!r}, que no anuncia como válido"


class TimeField(QTimeEdit):
    """Hora `HH:MM:SS` tal como la guarda el firmware."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setDisplayFormat("HH:mm:ss")

    def text_value(self) -> str:
        return self.time().toString("HH:mm:ss")

    def adopt(self, value: str, label: str = "") -> str | None:
        parsed = QTime.fromString(value, "HH:mm:ss")
        if not parsed.isValid():
            return f"{label or 'hora'}: la cámara devuelve {value!r}, que no es una hora"
        self.setTime(parsed)
        return None
