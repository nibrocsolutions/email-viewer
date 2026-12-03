"""A few local messages so the screens can be looked at before S3 is set up."""

from __future__ import annotations

import struct
import zlib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime


def _png(width: int, height: int, pixels: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    rows = []
    stride = width * 4
    for y in range(height):
        rows.append(b"\x00" + pixels[y * stride : (y + 1) * stride])
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")


def _seal_png() -> bytes:
    size = 48
    wax = (198, 83, 42)
    pixels = bytearray()
    center = (size - 1) / 2
    radius = 16
    for y in range(size):
        for x in range(size):
            dx = x - center
            dy = y - center
            distance = (dx * dx + dy * dy) ** 0.5
            if distance <= radius - 1:
                alpha = 255
            elif distance >= radius + 1:
                alpha = 0
            else:
                alpha = int(max(0, min(255, 255 * (radius + 1 - distance) / 2)))
            pixels.extend((*wax, alpha))
    return _png(size, size, bytes(pixels))


PNG = _seal_png()


def sample_objects(now: datetime | None = None) -> dict[str, bytes]:
    current = now or datetime.now(timezone.utc)
    return {
        "sample/walk.eml": _walk(current - timedelta(minutes=35)),
        "sample/invoice.eml": _invoice(current - timedelta(hours=26)),
        "sample/pier.eml": _pier(current - timedelta(days=3)),
    }


def _walk(when: datetime) -> bytes:
    message = EmailMessage()
    message["Subject"] = "Thursday site walk"
    message["From"] = "Maya Chen <maya@northline.example>"
    message["To"] = "Rob <rob@nibrocsolutions.com>"
    message["Date"] = format_datetime(when)
    message["Message-ID"] = "<walk.sample@northline.example>"
    message.set_content(
        "The gate code changed.\n\n"
        "Meet at the south door at 9. I left the revised sketch on the bench.\n\n"
        "Maya"
    )
    return message.as_bytes()


def _invoice(when: datetime) -> bytes:
    message = EmailMessage()
    message["Subject"] = "Invoice 1842 from Harbor Supply"
    message["From"] = "Harbor Supply <billing@harbor.example>"
    message["To"] = "Rob <rob@nibrocsolutions.com>"
    message["Cc"] = "Accounts <accounts@harbor.example>"
    message["Date"] = format_datetime(when)
    message["Message-ID"] = "<invoice.1842@harbor.example>"
    message.set_content(
        "Invoice 1842\n\n"
        "Copper fittings, 12 at $4.50\n"
        "Delivery, 1 at $18.00\n\n"
        "Please pay from the account on file."
    )
    html = """\
<html><body>
<p>Hello Rob,</p>
<p>Invoice <strong>1842</strong> is ready.</p>
<table>
<thead><tr><th>Item</th><th>Qty</th><th>Amount</th></tr></thead>
<tbody>
<tr><td>Copper fittings</td><td>12</td><td>$54.00</td></tr>
<tr><td>Delivery</td><td>1</td><td>$18.00</td></tr>
</tbody>
</table>
<p>Please pay from the account on file.</p>
<script>alert("no")</script>
<img src="https://images.example/harbor-logo.png" alt="Harbor Supply">
</body></html>
"""
    message.add_alternative(html, subtype="html")
    message.add_attachment(
        b"Invoice 1842\nCopper fittings 12\nDelivery 1\nTotal 72.00\n",
        maintype="text",
        subtype="plain",
        filename="invoice-1842.txt",
    )
    return message.as_bytes()


def _pier(when: datetime) -> bytes:
    message = EmailMessage()
    message["Subject"] = "Photo from the pier"
    message["From"] = "Jonah Ellis <jonah@ellis.example>"
    message["To"] = "Rob <rob@nibrocsolutions.com>"
    message["Reply-To"] = "Jonah Ellis <jonah@ellis.example>"
    message["Date"] = format_datetime(when)
    message["Message-ID"] = "<pier.sample@jonah.example>"
    message.set_content("The light was good just after six. The small mark is the seal.")
    html = """\
<html><body>
<p>The light was good just after six. The small mark is the seal.</p>
<img src="cid:seal@sample" alt="Seal">
<img src="http://127.0.0.1/track.png" alt="">
<img src="https://photos.example/pier.jpg" alt="Pier">
</body></html>
"""
    message.add_alternative(html, subtype="html")
    message.add_attachment(
        PNG,
        maintype="image",
        subtype="png",
        filename="seal.png",
        disposition="inline",
        cid="<seal@sample>",
    )
    return message.as_bytes()
