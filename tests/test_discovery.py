from ufocam.camera.discovery import _parse_probe_match

PROBE_MATCH = b"""<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
 xmlns:a="http://www.w3.org/2005/08/addressing"
 xmlns:d="http://docs.oasis-open.org/ws-dd/ns/discovery/2009/01">
<s:Body><d:ProbeMatches><d:ProbeMatch>
<a:EndpointReference><a:Address>urn:uuid:1419d68a-1dd2-11b2-a105-f00005047b34</a:Address></a:EndpointReference>
<d:Scopes>onvif://www.onvif.org/name/MC800S_AF onvif://www.onvif.org/location/city</d:Scopes>
<d:XAddrs>http://192.168.200.152/onvif/device_service</d:XAddrs>
</d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>"""


def test_parse_probe_match():
    dev = _parse_probe_match(PROBE_MATCH, "192.168.200.152")
    assert dev is not None
    assert dev.endpoint_reference == "urn:uuid:1419d68a-1dd2-11b2-a105-f00005047b34"
    assert dev.xaddrs == ("http://192.168.200.152/onvif/device_service",)
    assert "MC800S_AF" in dev.label


def test_rejects_dtd_payloads():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>'
    assert _parse_probe_match(evil, "10.0.0.1") is None


def test_rejects_oversized_payload():
    assert _parse_probe_match(b"<x>" + b"a" * 70_000 + b"</x>", "10.0.0.1") is None


def test_rejects_garbage():
    assert _parse_probe_match(b"no es xml", "10.0.0.1") is None
