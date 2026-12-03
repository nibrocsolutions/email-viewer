"""Remote images cannot point the server at itself."""

from __future__ import annotations

import socket

import pytest

from app.mail.images import ImageRefused, assert_public_host, fetch_remote_image, url_is_allowed


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/track.png",
        "http://localhost/x.png",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.1.2.3/a.png",
        "http://192.168.1.9/a.png",
        "http://[::1]/a.png",
        "http://user:pass@example.com/a.png",
        "http://example.com:22/a.png",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://printer.local/a.png",
        "http://metadata.google.internal/a.png",
    ],
)
def test_private_and_odd_urls_are_refused(url):
    assert url_is_allowed(url) is False


def test_public_https_url_is_allowed_without_a_connection():
    assert url_is_allowed("https://photos.example/pier.jpg") is True


def test_fetch_refuses_loopback_before_connecting(tmp_path):
    with pytest.raises(ImageRefused):
        fetch_remote_image("http://127.0.0.1/track.png", tmp_path)


def test_dns_that_points_at_a_private_address_is_refused(monkeypatch):
    def fake_getaddrinfo(*_args, **_kwargs):
        return [(socket.AF_INET, 0, 0, "", ("10.0.0.1", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ImageRefused):
        assert_public_host("photos.example")


def test_dns_that_points_at_a_public_address_is_allowed(monkeypatch):
    def fake_getaddrinfo(*_args, **_kwargs):
        return [(socket.AF_INET, 0, 0, "", ("1.1.1.1", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    assert_public_host("photos.example")
