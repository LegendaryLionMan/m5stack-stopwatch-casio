"""tools/png_inspect.py — Pure-Python PNG chunk parser & scanline unfilter helper."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import struct
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_BPP_BY_COLOR_TYPE = {
    0: 1,  # grayscale
    2: 3,  # RGB
    3: 1,  # indexed
    4: 2,  # grayscale + alpha
    6: 4,  # RGBA
}


@dataclass(frozen=True)
class DecodedPng:
    width: int
    height: int
    bit_depth: int
    color_type: int
    compression: int
    filter_method: int
    interlace: int
    pixels: bytes  # Row-major decoded scanlines (no filter byte)

    @property
    def bpp(self) -> int:
        return _BPP_BY_COLOR_TYPE[self.color_type]

    def pixel(self, x: int, y: int) -> tuple[int, ...]:
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError(f"Pixel {(x, y)} out of bounds for {self.width}x{self.height}")
        bpp = self.bpp
        offset = (y * self.width + x) * bpp
        return tuple(self.pixels[offset:offset + bpp])


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def parse_png_bytes(data: bytes, *, source: str = "<bytes>", decode_pixels: bool = True) -> DecodedPng:
    if len(data) < 8 or data[:8] != PNG_SIGNATURE:
        raise ValueError(f"{source} is not a PNG file")

    pos = 8
    ihdr: tuple[int, int, int, int, int, int, int] | None = None
    idat = bytearray()
    saw_iend = False

    while pos < len(data):
        if pos + 12 > len(data):
            raise ValueError(f"Truncated PNG chunk header in {source}")
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        chunk_type = data[pos + 4:pos + 8]
        payload_end = pos + 8 + length
        if payload_end + 4 > len(data):
            raise ValueError(f"Truncated PNG chunk {chunk_type!r} in {source}")
        payload = data[pos + 8:payload_end]
        expected_crc = struct.unpack(">I", data[payload_end:payload_end + 4])[0]
        actual_crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
        if expected_crc != actual_crc:
            raise ValueError(f"CRC mismatch in chunk {chunk_type!r} of {source}")

        if chunk_type == b"IHDR":
            if len(payload) != 13:
                raise ValueError(f"Invalid IHDR length {len(payload)} in {source}")
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif chunk_type == b"IDAT":
            if ihdr is None:
                raise ValueError(f"IDAT before IHDR in {source}")
            idat.extend(payload)
        elif chunk_type == b"IEND":
            saw_iend = True
            break
        pos = payload_end + 4

    if ihdr is None:
        raise ValueError(f"Missing IHDR in {source}")
    if not saw_iend:
        raise ValueError(f"Missing IEND in {source}")

    width, height, bit_depth, color_type, compression, filter_method, interlace = ihdr
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid PNG dimensions {width}x{height} in {source}")
    if not decode_pixels:
        return DecodedPng(width, height, bit_depth, color_type, compression, filter_method, interlace, b"")

    if bit_depth != 8:
        raise ValueError(f"Unsupported PNG bit depth {bit_depth} in {source}")
    if color_type not in _BPP_BY_COLOR_TYPE:
        raise ValueError(f"Unsupported PNG color type {color_type} in {source}")
    if compression != 0 or filter_method != 0:
        raise ValueError(f"Unsupported PNG compression/filter method {(compression, filter_method)} in {source}")
    if interlace != 0:
        raise ValueError(f"Interlaced PNG is not supported ({source})")
    if not idat:
        raise ValueError(f"Missing IDAT data in {source}")

    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as error:
        raise ValueError(f"Corrupt IDAT stream in {source}: {error}") from error

    bpp = _BPP_BY_COLOR_TYPE[color_type]
    row_bytes = width * bpp
    expected_raw = (1 + row_bytes) * height
    if len(raw) != expected_raw:
        raise ValueError(f"Unexpected decompressed PNG size in {source}: got {len(raw)}, expected {expected_raw}")

    pixels = bytearray(height * row_bytes)
    prev_row = bytes(row_bytes)
    in_stride = 1 + row_bytes

    for y in range(height):
        row_start = y * in_stride
        filt = raw[row_start]
        src = memoryview(raw)[row_start + 1:row_start + in_stride]
        recon = bytearray(row_bytes)

        if filt == 0:
            recon[:] = src
        elif filt == 1:
            for i in range(row_bytes):
                left = recon[i - bpp] if i >= bpp else 0
                recon[i] = (src[i] + left) & 0xFF
        elif filt == 2:
            for i in range(row_bytes):
                recon[i] = (src[i] + prev_row[i]) & 0xFF
        elif filt == 3:
            for i in range(row_bytes):
                left = recon[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                recon[i] = (src[i] + ((left + up) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(row_bytes):
                left = recon[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp] if i >= bpp else 0
                recon[i] = (src[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG scanline filter {filt} at row {y} in {source}")

        out_start = y * row_bytes
        pixels[out_start:out_start + row_bytes] = recon
        prev_row = bytes(recon)

    return DecodedPng(width, height, bit_depth, color_type, compression, filter_method, interlace, bytes(pixels))


def decode_png(path: Path, *, decode_pixels: bool = True) -> DecodedPng:
    p = Path(path)
    return parse_png_bytes(p.read_bytes(), source=str(p), decode_pixels=decode_pixels)


def verify_round_rgba_png(path: Path, *, size: int = 468) -> DecodedPng:
    png = decode_png(path, decode_pixels=True)
    if (png.width, png.height, png.bit_depth, png.color_type) != (size, size, 8, 6):
        raise ValueError(
            f"{path} must be {size}x{size} 8-bit RGBA, got {(png.width, png.height, png.bit_depth, png.color_type)}"
        )
    last = size - 1
    for x, y in ((0, 0), (last, 0), (0, last), (last, last)):
        alpha = png.pixel(x, y)[3]
        if alpha != 0:
            raise ValueError(f"{path} corner {(x, y)} is not transparent (alpha={alpha})")
    return png
