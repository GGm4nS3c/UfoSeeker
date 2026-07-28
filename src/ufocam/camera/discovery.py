"""Descubrimiento WS-Discovery (validado contra la Asecam en modo mirrored).

Multicast SOAP-over-UDP a 239.255.255.250:3702. En WSL2 modo NAT no funciona
(documentado); en host nativo o WSL mirrored sí.
"""

from __future__ import annotations

import socket
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass

MULTICAST_ADDR = ("239.255.255.250", 3702)

_NS = {
    "a": "http://www.w3.org/2005/08/addressing",
    "d": "http://docs.oasis-open.org/ws-dd/ns/discovery/2009/01",
    # dialecto 2005/04 usado por dispositivos antiguos
    "d05": "http://schemas.xmlsoap.org/ws/2005/04/discovery",
}


@dataclass(frozen=True)
class DiscoveredDevice:
    endpoint_reference: str | None
    xaddrs: tuple[str, ...]
    scopes: tuple[str, ...]
    source_ip: str

    @property
    def label(self) -> str:
        name = next((s.split("/name/")[-1] for s in self.scopes if "/name/" in s), None)
        return f"{name or 'ONVIF'} @ {self.source_ip}"


def _build_probe() -> bytes:
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
 xmlns:a="{_NS['a']}" xmlns:d="{_NS['d']}">
<s:Header>
<a:Action>http://docs.oasis-open.org/ws-dd/ns/discovery/2009/01/Probe</a:Action>
<a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID>
<a:To>urn:docs-oasis-open-org:ws-dd:ns:discovery:2009:01</a:To>
</s:Header>
<s:Body><d:Probe/></s:Body></s:Envelope>'''.encode()


def default_local_ip() -> str:
    """IP local de la ruta por defecto (sin enviar tráfico real)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "0.0.0.0"
    finally:
        s.close()


def discover(timeout: float = 4.0, local_ip: str | None = None) -> list[DiscoveredDevice]:
    local_ip = local_ip or default_local_ip()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    if local_ip != "0.0.0.0":
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local_ip))
            sock.bind((local_ip, 0))
        except OSError:
            sock.bind(("0.0.0.0", 0))
    else:
        sock.bind(("0.0.0.0", 0))

    sock.settimeout(0.35)
    # Probe repetido: UDP multicast se pierde con facilidad
    for _ in range(2):
        sock.sendto(_build_probe(), MULTICAST_ADDR)

    found: dict[str, DiscoveredDevice] = {}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            payload, peer = sock.recvfrom(65535)
        except TimeoutError:
            continue
        except OSError:
            break
        dev = _parse_probe_match(payload, peer[0])
        if dev:
            found[dev.endpoint_reference or ",".join(dev.xaddrs)] = dev
    sock.close()
    return list(found.values())


_MAX_PAYLOAD = 64 * 1024


def _parse_probe_match(payload: bytes, source_ip: str) -> DiscoveredDevice | None:
    # Los ataques de expansión de entidades (billion laughs/XXE) requieren una
    # DTD; ningún ProbeMatch legítimo la trae. Rechazar antes de parsear.
    if len(payload) > _MAX_PAYLOAD or b"<!DOCTYPE" in payload or b"<!ENTITY" in payload:
        return None
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return None
    for ns in ("d", "d05"):
        match = root.find(f".//{{{_NS[ns]}}}ProbeMatch")
        if match is None:
            continue
        epr = match.findtext(f"{{{_NS['a']}}}EndpointReference/{{{_NS['a']}}}Address")
        xaddrs = tuple((match.findtext(f"{{{_NS[ns]}}}XAddrs") or "").split())
        scopes = tuple((match.findtext(f"{{{_NS[ns]}}}Scopes") or "").split())
        if xaddrs:
            return DiscoveredDevice(epr, xaddrs, scopes, source_ip)
    return None
