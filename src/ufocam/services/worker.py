"""Ejecución de operaciones de red fuera del hilo GUI (regla del handoff §4)."""

from __future__ import annotations

import traceback
from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Job(QRunnable):
    def __init__(self, fn: Callable, signals: _Signals):
        super().__init__()
        self.fn = fn
        self.signals = signals

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception:
            self.signals.failed.emit(traceback.format_exc(limit=3))
        else:
            self.signals.done.emit(result)


# Mantiene vivos los emisores hasta que el callback se entrega en el hilo GUI;
# sin esto, Qt puede destruirlos con la emisión aún en cola y el callback se
# pierde en silencio.
_ACTIVE: set[_Signals] = set()


def run_async(fn: Callable, on_done: Callable, on_error: Callable) -> None:
    """Ejecuta fn() en el pool global; los callbacks llegan al hilo GUI."""
    signals = _Signals()
    _ACTIVE.add(signals)

    def _cleanup(_=None) -> None:
        _ACTIVE.discard(signals)

    signals.done.connect(on_done)
    signals.done.connect(_cleanup)
    signals.failed.connect(on_error)
    signals.failed.connect(_cleanup)
    QThreadPool.globalInstance().start(_Job(fn, signals))
