"""Pure-stdlib RGB PNG banner generator for Yandex Direct RSYA adimages_add (zero deps)."""

from __future__ import annotations

import base64
import struct
import zlib

from .creatives import normalize_brand_colors

DIRECT_MIN_IMAGE_PX = 450
DIRECT_MAX_IMAGE_PX = 5000
DIRECT_MAX_IMAGE_BYTES = 10 * 1024 * 1024


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.lstrip("#")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _clamp_dim(value: int, fallback: int = 600) -> int:
    try:
        dim = int(value)
    except (TypeError, ValueError):
        dim = fallback
    return max(DIRECT_MIN_IMAGE_PX, min(DIRECT_MAX_IMAGE_PX, dim))


def render_branded_png_bytes(
    *,
    width: int = 600,
    height: int = 600,
    brand_colors: list[str] | tuple[str, ...] | None = None,
) -> bytes:
    """Render a valid RGB PNG using project brand colors meeting Direct REGULAR limits.

    Produces a clean diagonal gradient background, a thin accent bar, and a dark bottom
    plate using only Python stdlib (`struct`, `zlib`).
    """
    w = _clamp_dim(width, 600)
    h = _clamp_dim(height, 600)
    primary_hex, dark_hex, accent_hex = normalize_brand_colors(brand_colors)
    pr, pg, pb = _hex_to_rgb(primary_hex)
    dr, dg, db = _hex_to_rgb(dark_hex)
    ar, ag, ab = _hex_to_rgb(accent_hex)

    plate_h = max(1, int(h * 0.18))
    plate_y = h - plate_h
    accent_h = max(4, int(h * 0.012))
    accent_y_start = plate_y - accent_h
    cx = int(w * 0.72)
    cy = int(h * 0.36)
    circle_r_sq = (min(w, h) * 0.24) ** 2

    raw_rows = bytearray()
    denom = float(max(1, (w - 1) + (h - 1)))
    row_x_fracs = [x / denom for x in range(w)]
    plate_row = b"\x00" + bytes((dr, dg, db)) * w
    accent_row = b"\x00" + bytes((ar, ag, ab)) * w

    for y in range(h):
        if y >= plate_y:
            raw_rows.extend(plate_row)
            continue
        if y >= accent_y_start:
            raw_rows.extend(accent_row)
            continue
        y_frac = y / denom
        dy_sq = (y - cy) ** 2
        raw_rows.append(0)  # PNG filter type 0 (None)
        for x in range(w):
            t = row_x_fracs[x] + y_frac
            inv = 1.0 - t
            r = int(pr * inv + dr * t)
            g = int(pg * inv + dg * t)
            b = int(pb * inv + db * t)
            if (x - cx) ** 2 + dy_sq <= circle_r_sq:
                r = int(r * 0.78 + ar * 0.22)
                g = int(g * 0.78 + ag * 0.22)
                b = int(b * 0.78 + ab * 0.22)
            raw_rows.append(r)
            raw_rows.append(g)
            raw_rows.append(b)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
    if len(png) > DIRECT_MAX_IMAGE_BYTES:
        raise ValueError("generated_png_exceeds_direct_limit")
    return png


def render_branded_png_b64(
    *,
    width: int = 600,
    height: int = 600,
    brand_colors: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Return standard base64-encoded PNG bytes suitable for Direct API adimages.add."""
    return base64.b64encode(
        render_branded_png_bytes(width=width, height=height, brand_colors=brand_colors)
    ).decode("ascii")


def _extract_image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Extract (width, height) from PNG IHDR or JPEG SOF header using pure stdlib."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24 and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    if data.startswith(b"\xff\xd8\xff"):
        idx = 2
        length = len(data)
        while idx + 4 <= length:
            if data[idx] != 0xFF:
                break
            while idx < length and data[idx] == 0xFF:
                idx += 1
            if idx >= length:
                break
            marker = data[idx]
            idx += 1
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                continue
            if idx + 2 > length:
                break
            seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
            if seg_len < 2 or idx + seg_len > length:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if seg_len >= 7 and idx + 7 <= length:
                    h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
                    return w, h
                break
            idx += seg_len
    return None


DIRECT_MAX_INLINE_IMAGE_BYTES = 170 * 1024


def is_valid_image_b64(
    raw_b64: str | None,
    *,
    max_bytes: int = DIRECT_MAX_INLINE_IMAGE_BYTES,
    check_dimensions: bool = True,
) -> bool:
    """Validate base64 PNG/JPEG size and Direct REGULAR dimensions (450..5000px)."""
    if not isinstance(raw_b64, str) or not raw_b64.strip():
        return False
    compact = raw_b64.strip()
    if compact.startswith("data:") and "," in compact:
        compact = compact.split(",", 1)[1].strip()
    eff_max = min(int(max_bytes), DIRECT_MAX_IMAGE_BYTES)
    if len(compact) > (eff_max * 4 // 3) + 16:
        return False
    try:
        decoded = base64.b64decode(compact, validate=True)
    except (ValueError, TypeError):
        return False
    if not decoded or len(decoded) > eff_max:
        return False
    if not (decoded.startswith(b"\x89PNG\r\n\x1a\n") or decoded.startswith(b"\xff\xd8\xff")):
        return False
    if check_dimensions:
        dims = _extract_image_dimensions(decoded)
        if dims is None:
            return False
        w, h = dims
        if not (DIRECT_MIN_IMAGE_PX <= w <= DIRECT_MAX_IMAGE_PX and DIRECT_MIN_IMAGE_PX <= h <= DIRECT_MAX_IMAGE_PX):
            return False
    return True
