"""Identifies an image from its bytes (never from the file name or the client's MIME type) and reads its size.

Supports PNG, JPEG, GIF and WebP. No image decoding happens, so a malicious file cannot exploit an
image library.
"""
import struct

# Largest width or height accepted, to reject absurd or corrupt headers.
MAX_DIMENSION = 20000

_TYPES = {
    "png": ("image/png", "png"),
    "jpeg": ("image/jpeg", "jpg"),
    "gif": ("image/gif", "gif"),
    "webp": ("image/webp", "webp"),
}
_JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _read_png(buf: bytes):
    if len(buf) < 24 or buf[:8] != bytes.fromhex("89504e470d0a1a0a") or buf[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", buf[16:24])
    return "png", width, height


def _read_gif(buf: bytes):
    if len(buf) < 10 or buf[:6] not in (b"GIF87a", b"GIF89a"):
        return None
    width, height = struct.unpack("<HH", buf[6:10])
    return "gif", width, height


def _read_webp(buf: bytes):
    if len(buf) < 30 or buf[:4] != b"RIFF" or buf[8:12] != b"WEBP":
        return None
    chunk = buf[12:16]
    if chunk == b"VP8 ":
        width, height = struct.unpack("<HH", buf[26:30])
        return "webp", width & 0x3FFF, height & 0x3FFF
    if chunk == b"VP8L":
        if buf[20] != 0x2F:
            return None
        b0, b1, b2, b3 = buf[21:25]
        return "webp", 1 + (((b1 & 0x3F) << 8) | b0), 1 + (((b3 & 0x0F) << 10) | (b2 << 2) | ((b1 & 0xC0) >> 6))
    if chunk == b"VP8X":
        return "webp", 1 + int.from_bytes(buf[24:27], "little"), 1 + int.from_bytes(buf[27:30], "little")
    return None


def _read_jpeg(buf: bytes):
    if len(buf) < 4 or buf[0] != 0xFF or buf[1] != 0xD8:
        return None
    offset = 2
    while offset + 9 < len(buf):
        if buf[offset] != 0xFF:
            return None
        marker = buf[offset + 1]
        if marker == 0xFF:
            offset += 1  # fill byte
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            offset += 2  # markers without a length
            continue
        if marker in _JPEG_SOF:
            height, width = struct.unpack(">HH", buf[offset + 5 : offset + 9])
            return "jpeg", width, height
        (length,) = struct.unpack(">H", buf[offset + 2 : offset + 4])
        if length < 2:
            return None
        offset += 2 + length
    return None


def detect_image(data: bytes) -> dict | None:
    """Detects a supported image and its size from the file's bytes.

    Returns:
        `{ type, mime, ext, width, height }`, or None if the bytes are not a valid PNG, JPEG, GIF or WebP.
    """
    if not isinstance(data, (bytes, bytearray)):
        return None
    try:
        info = _read_png(data) or _read_gif(data) or _read_webp(data) or _read_jpeg(data)
    except (struct.error, IndexError, ValueError):
        return None  # truncated or corrupt header
    if not info:
        return None
    kind, width, height = info
    if not (0 < width <= MAX_DIMENSION and 0 < height <= MAX_DIMENSION):
        return None
    mime, ext = _TYPES[kind]
    return {"type": kind, "mime": mime, "ext": ext, "width": width, "height": height}
