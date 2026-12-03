"""Remote images are fetched by this server, and only for a URL that was in a saved message.

Private, loopback, and link-local addresses are refused so a message cannot
point the server at itself or at the cloud metadata address.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urlparse
import urllib.request

IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp"}
MAX_IMAGE_BYTES = 5_000_000
_HOST = re.compile(r"[a-z0-9.-]+\Z")
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".home.arpa")
_BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata.internal"}


class ImageRefused(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ImageRefused("redirect")


def url_is_allowed(url: str) -> bool:
    if not url or len(url) > 2000 or any(char in url for char in "\\\r\n\t"):
        return False
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False
    if parsed.username or parsed.password:
        return False
    if parsed.port not in {None, 80, 443}:
        return False
    host = parsed.hostname or ""
    if _parse_ip(host) is not None:
        ip = _parse_ip(host)
        return bool(ip and ip.is_global)
    return _hostname_ok(host)


def assert_public_host(host: str) -> None:
    ip = _parse_ip(host)
    if ip is not None:
        if not ip.is_global:
            raise ImageRefused("private address")
        return
    if not _hostname_ok(host):
        raise ImageRefused("host")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ImageRefused("dns") from exc
    if not infos:
        raise ImageRefused("dns")
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise ImageRefused("private address")


def fetch_remote_image(url: str, cache_dir: Path) -> tuple[bytes, str]:
    if not url_is_allowed(url):
        raise ImageRefused("url")
    host = urlparse(url).hostname or ""
    assert_public_host(host)
    digest = _digest(url)
    cached = cache_dir / digest
    kind_path = cache_dir / f"{digest}.type"
    if cached.is_file() and kind_path.is_file():
        kind = kind_path.read_text(encoding="utf-8").strip()
        if kind in IMAGE_TYPES:
            return cached.read_bytes(), kind
    request = urllib.request.Request(url, headers={"User-Agent": "email-viewer"})
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=8) as response:
            kind = response.headers.get_content_type()
            if kind not in IMAGE_TYPES:
                raise ImageRefused("type")
            data = response.read(MAX_IMAGE_BYTES + 1)
    except ImageRefused:
        raise
    except Exception as exc:
        raise ImageRefused("fetch") from exc
    if len(data) > MAX_IMAGE_BYTES or not data:
        raise ImageRefused("size")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    kind_path.write_text(kind, encoding="utf-8")
    return data, kind


def _digest(url: str) -> str:
    import hashlib

    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


def _parse_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    text = (host or "").strip()
    if not text:
        return None
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        pass
    if text.isdigit():
        try:
            return ipaddress.ip_address(int(text))
        except ValueError:
            return None
    return None


def _hostname_ok(host: str) -> bool:
    lowered = (host or "").strip().lower().rstrip(".")
    if not lowered or len(lowered) > 253:
        return False
    if lowered in _BLOCKED_HOSTS or lowered.endswith(_BLOCKED_SUFFIXES):
        return False
    if lowered.startswith(".") or ".." in lowered:
        return False
    return _HOST.fullmatch(lowered) is not None
