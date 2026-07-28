from ufocam.config import CameraSettings


def test_rtsp_url_with_credentials(monkeypatch):
    monkeypatch.setenv("ASECAM_IP", "10.1.2.3")
    monkeypatch.setenv("ASECAM_USER", "admin")
    monkeypatch.setenv("ASECAM_PASSWORD", "secreto")
    s = CameraSettings()
    assert s.rtsp_url("/stream0") == "rtsp://admin:secreto@10.1.2.3:554/stream0"


def test_redacted_url_never_contains_password(monkeypatch):
    monkeypatch.setenv("ASECAM_PASSWORD", "secreto")
    s = CameraSettings()
    assert "secreto" not in s.rtsp_url_redacted()
    assert "***" in s.rtsp_url_redacted()


def test_url_without_password_has_no_auth(monkeypatch):
    monkeypatch.delenv("ASECAM_PASSWORD", raising=False)
    s = CameraSettings()
    assert "@" not in s.rtsp_url()
