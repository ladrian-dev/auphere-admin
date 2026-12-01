"""Validate and re-encode the images attached to a support ticket (spec 087, R1/R2).

The browser normalises every image before uploading it, but the browser is not
to be trusted: this module decides, from the bytes, whether something is a PNG,
a JPEG or a WebP, refuses anything else (SVG above all), refuses canvases big
enough to be a decompression bomb, and re-encodes the pixels so that no
metadata (EXIF, GPS, comments) survives.

**This is the only module that imports Pillow.** The worker imports
``nexus_api`` and must not need it.
"""

from __future__ import annotations

import io
import re
import unicodedata
import warnings
from dataclasses import dataclass
from typing import Final

from PIL import Image

from nexus_api.db.models.support_ticket import FILENAME_MAX, MAX_IMAGE_BYTES

#: An 8K screenshot is 33 M pixels. Anything above 40 M is refused from the
#: header, before a single pixel is decoded.
MAX_PIXELS: Final = 40_000_000

REASON_TOO_LARGE: Final = "too_large"
REASON_UNSUPPORTED: Final = "unsupported_type"

_PNG: Final = b"\x89PNG\r\n\x1a\n"
_JPEG: Final = b"\xff\xd8\xff"

#: content type → (Pillow format, extension)
_FORMATS: Final[dict[str, tuple[str, str]]] = {
    "image/png": ("PNG", "png"),
    "image/jpeg": ("JPEG", "jpg"),
    "image/webp": ("WEBP", "webp"),
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class ImageRejected(ValueError):
    """Not an image we keep. ``reason`` is ``too_large`` or ``unsupported_type``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ProcessedImage:
    content: bytes
    content_type: str
    width: int
    height: int
    filename: str


def sniff(data: bytes) -> str | None:
    """The content type the bytes really are, or ``None``."""
    if data.startswith(_PNG):
        return "image/png"
    if data.startswith(_JPEG):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def safe_filename(raw: str, content_type: str) -> str:
    """A display name with no path, no control characters, the right extension
    and at most ``FILENAME_MAX`` characters."""
    extension = _FORMATS[content_type][1]
    name = re.split(r"[\\/]", raw or "")[-1]
    name = unicodedata.normalize("NFC", _CONTROL.sub("", name)).strip().strip(".")
    stem = name.rsplit(".", 1)[0].strip() if "." in name else name
    if not stem:
        stem = "captura"
    stem = stem[: FILENAME_MAX - len(extension) - 1]
    return f"{stem}.{extension}"


def process_image(data: bytes, filename: str) -> ProcessedImage:
    """Validate ``data`` and return it re-encoded, or raise :class:`ImageRejected`."""
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageRejected(REASON_TOO_LARGE)
    content_type = sniff(data)
    if content_type is None:
        raise ImageRejected(REASON_UNSUPPORTED)
    fmt, _ext = _FORMATS[content_type]
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            image = Image.open(io.BytesIO(data))
            if image.format != fmt:
                raise ImageRejected(REASON_UNSUPPORTED)
            width, height = image.size
            if width <= 0 or height <= 0:
                raise ImageRejected(REASON_UNSUPPORTED)
            if width * height > MAX_PIXELS:
                raise ImageRejected(REASON_TOO_LARGE)
            image.load()
        except ImageRejected:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ImageRejected(REASON_TOO_LARGE) from None
        except Exception:
            raise ImageRejected(REASON_UNSUPPORTED) from None

    out = io.BytesIO()
    if fmt == "JPEG":
        image.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
    elif fmt == "WEBP":
        image.convert("RGBA").save(out, "WEBP", quality=90)
    else:
        keep = image if image.mode in ("RGB", "RGBA", "L", "LA", "P") else image.convert("RGBA")
        keep.save(out, "PNG", optimize=True)
    content = out.getvalue()
    if len(content) > MAX_IMAGE_BYTES:
        raise ImageRejected(REASON_TOO_LARGE)
    return ProcessedImage(
        content=content,
        content_type=content_type,
        width=width,
        height=height,
        filename=safe_filename(filename, content_type),
    )


__all__ = [
    "MAX_PIXELS",
    "REASON_TOO_LARGE",
    "REASON_UNSUPPORTED",
    "ImageRejected",
    "ProcessedImage",
    "process_image",
    "safe_filename",
    "sniff",
]
