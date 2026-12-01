"""Spec 087 (2.2, 2.3): solo PNG, JPEG o WebP de verdad, re-codificados y sin metadatos."""

from __future__ import annotations

import io
import struct
import zlib

import pytest
from PIL import Image

from nexus_api.services.support_tickets.images import (
    MAX_PIXELS,
    ImageRejected,
    process_image,
    safe_filename,
)


def _encode(fmt: str, size: tuple[int, int] = (40, 30), **save: object) -> bytes:
    mode = "RGBA" if fmt in ("PNG", "WEBP") else "RGB"
    buf = io.BytesIO()
    Image.new(mode, size, (200, 30, 30, 255) if mode == "RGBA" else (200, 30, 30)).save(
        buf, fmt, **save
    )
    return buf.getvalue()


@pytest.mark.parametrize(
    ("fmt", "content_type"),
    [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")],
)
def test_real_images_come_back_reencoded(fmt: str, content_type: str) -> None:
    out = process_image(_encode(fmt), "captura.png")
    assert out.content_type == content_type
    assert (out.width, out.height) == (40, 30)
    reopened = Image.open(io.BytesIO(out.content))
    assert reopened.format == fmt


def test_exif_is_gone() -> None:
    exif = Image.Exif()
    exif[0x010F] = "Fabricante con GPS"  # Make
    raw = _encode("JPEG", exif=exif.tobytes())
    assert b"Fabricante con GPS" in raw
    out = process_image(raw, "foto.jpg")
    assert b"Fabricante con GPS" not in out.content
    assert not Image.open(io.BytesIO(out.content)).getexif()


@pytest.mark.parametrize(
    "data",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        b"%PDF-1.7\n%...",
        b"\x89PNG\r\n\x1a\n" + b"not really a png",
        b"",
        b"GIF89a....",
    ],
)
def test_anything_else_is_unsupported(data: bytes) -> None:
    with pytest.raises(ImageRejected) as err:
        process_image(data, "x.png")
    assert err.value.reason == "unsupported_type"


def test_more_than_5_mb_is_too_large() -> None:
    with pytest.raises(ImageRejected) as err:
        process_image(b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024), "x.png")
    assert err.value.reason == "too_large"


def _png_header_only(width: int, height: int) -> bytes:
    """A PNG that claims a canvas without carrying its pixels."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00"))
        + chunk(b"IEND", b"")
    )


def test_a_decompression_bomb_is_too_large() -> None:
    # A tiny file that claims a huge canvas: checked from the header, before decoding.
    side = int(MAX_PIXELS**0.5) + 10
    raw = _png_header_only(side, side)
    assert len(raw) < 1024
    with pytest.raises(ImageRejected) as err:
        process_image(raw, "bomb.png")
    assert err.value.reason == "too_large"


@pytest.mark.parametrize(
    ("raw", "content_type", "expected"),
    [
        ("../../etc/passwd", "image/png", "passwd.png"),
        ("C:\\Users\\ana\\captura 1.PNG", "image/png", "captura 1.png"),
        ("evil\x00name\x1f.jpg", "image/jpeg", "evilname.jpg"),
        ("", "image/webp", "captura.webp"),
        ("a" * 300 + ".png", "image/png", "a" * 116 + ".png"),
        ("foto.png", "image/jpeg", "foto.jpg"),
    ],
)
def test_safe_filename(raw: str, content_type: str, expected: str) -> None:
    assert safe_filename(raw, content_type) == expected
