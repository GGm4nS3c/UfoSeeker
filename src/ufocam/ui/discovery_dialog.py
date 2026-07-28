"""Diálogo de descubrimiento WS-Discovery con alta manual por IP."""

from __future__ import annotations

import re

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from ufocam.camera.discovery import discover
from ufocam.services.worker import run_async


class DiscoveryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Descubrir cámaras ONVIF")
        self.selected_host: str | None = None

        layout = QVBoxLayout(self)
        self.info = QLabel("Buscando en la LAN (multicast 3702)…")
        layout.addWidget(self.info)
        self.listing = QListWidget()
        self.listing.itemDoubleClicked.connect(self._accept_item)
        layout.addWidget(self.listing)

        manual_row = QHBoxLayout()
        self.manual_ip = QLineEdit()
        self.manual_ip.setPlaceholderText("IP manual, ej. 192.168.200.152")
        manual_btn = QPushButton("Usar IP")
        manual_btn.clicked.connect(self._accept_manual)
        manual_row.addWidget(self.manual_ip)
        manual_row.addWidget(manual_btn)
        layout.addLayout(manual_row)

        self.rescan = QPushButton("Volver a buscar")
        self.rescan.clicked.connect(self._scan)
        layout.addWidget(self.rescan)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._scanning = False
        self._scan()

    def _scan(self) -> None:
        # Cada búsqueda tarda 3 s. Sin este cerrojo, pulsar varias veces lanzaba
        # búsquedas solapadas cuyos resultados se acumulaban en la misma lista y
        # cada cámara aparecía dos o tres veces.
        if self._scanning:
            return
        self._scanning = True
        self.rescan.setEnabled(False)
        self.info.setText("Buscando en la LAN (multicast 3702)…")
        self.listing.clear()
        run_async(
            lambda: discover(timeout=3.0),
            self._on_found,
            self._on_error,
        )

    def _on_error(self, err: str) -> None:
        self._scanning = False
        self.rescan.setEnabled(True)
        self.info.setText(f"Error de búsqueda: {err.splitlines()[-1] if err else err}")

    def _on_found(self, devices) -> None:
        self._scanning = False
        self.rescan.setEnabled(True)
        if not devices:
            self.info.setText(
                "Nada encontrado (¿multicast bloqueado/VLAN?). Usa la IP manual."
            )
            return
        self.info.setText(f"{len(devices)} dispositivo(s):")
        for dev in devices:
            item = QListWidgetItem(f"{dev.label}  —  {dev.xaddrs[0] if dev.xaddrs else ''}")
            item.setData(0x0100, dev.source_ip)
            self.listing.addItem(item)

    def _accept_item(self, item: QListWidgetItem) -> None:
        self.selected_host = item.data(0x0100)
        self.accept()

    def _accept_manual(self) -> None:
        ip = self.manual_ip.text().strip()
        if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip):
            self.selected_host = ip
            self.accept()
        else:
            self.info.setText("IP inválida")
