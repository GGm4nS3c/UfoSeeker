"""Transporte SOAP mínimo para la Asecam (gSOAP 2.8, sin WS-Security).

La cámara acepta cualquier operación en cualquier ruta del puerto 80 y hoy tiene
la autenticación ONVIF deshabilitada. Cuando se habilite habrá que añadir
UsernameToken (digest) a la cabecera; el resto de este módulo no cambia.

Se parsea con expresiones regulares en lugar de un árbol XML completo: las
respuestas de este firmware son planas y con prefijos estables (trt2:, tt:...),
y así el núcleo queda sin dependencias. Si otro firmware rompe este supuesto,
sustituir por lxml sin tocar a los llamadores.
"""

from __future__ import annotations

import re
import urllib.request

NSMAP = {
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "tr2": "http://www.onvif.org/ver20/media/wsdl",
    "timg": "http://www.onvif.org/ver20/imaging/wsdl",
    "tptz": "http://www.onvif.org/ver20/ptz/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
}


class SoapFault(RuntimeError):
    pass


class SoapTransport:
    def __init__(self, host: str, port: int = 80, timeout: float = 10.0):
        self.base = f"http://{host}:{port}"
        self.timeout = timeout

    def request(self, path: str, body: str) -> str:
        ns = " ".join(f'xmlns:{k}="{v}"' for k, v in NSMAP.items())
        envelope = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" {ns}>'
            f"<s:Body>{body}</s:Body></s:Envelope>"
        )
        req = urllib.request.Request(
            f"{self.base}{path}",
            envelope.encode(),
            {"Content-Type": "application/soap+xml"},
        )
        text = urllib.request.urlopen(req, timeout=self.timeout).read().decode(errors="replace")
        if "Fault" in text:
            reason = tag(text, "Text") or tag(text, "Value") or "SOAP Fault sin detalle"
            raise SoapFault(reason)
        return text


# --- helpers de parseo (prefijo-agnósticos) ---

def tag(xml: str, name: str, default: str | None = None) -> str | None:
    m = re.search(rf"<[\w-]+:{name}>([^<]+)</[\w-]+:{name}>", xml)
    return m.group(1) if m else default


def tags(xml: str, name: str) -> list[str]:
    return re.findall(rf"<[\w-]+:{name}>([^<]+)</[\w-]+:{name}>", xml)


def block(xml: str, name: str) -> str:
    m = re.search(rf"<[\w-]+:{name}[^>]*>(.*?)</[\w-]+:{name}>", xml, re.DOTALL)
    return m.group(1) if m else ""


def blocks(xml: str, name: str) -> list[str]:
    return [m.group(1) for m in re.finditer(rf"<[\w-]+:{name}[^>]*>(.*?)</[\w-]+:{name}>", xml, re.DOTALL)]


def attr_of(xml: str, name: str, attrname: str = "token") -> str | None:
    m = re.search(rf'<[\w-]+:{name}[^>]*\b{attrname}="([^"]+)"', xml)
    return m.group(1) if m else None
