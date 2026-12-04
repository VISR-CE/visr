"""Read what the menu generator needs from a PNG, with the standard library only: its size and the rows its picture
covers. The menus' row art is a band in a padded picture (the disc's `option_bkds` is a 96 px band in 128 px), and a
row's frame is sized from the band, so the band has to be measured, not assumed (tools/xbox_menus.py's `band_frame`)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import zlib

SIGNATURE = b'\x89PNG\r\n\x1a\n'


def _rows(path: Path):
    """(width, height, [bytes of each row, RGBA]) of an 8-bit RGBA PNG that is not interlaced"""
    data = Path(path).read_bytes()
    if data[:8] != SIGNATURE:
        raise ValueError(f'{path}: not a PNG')
    position, header, packed = 8, None, b''
    while position < len(data):
        length = int.from_bytes(data[position:position + 4], 'big')
        kind, body = data[position + 4:position + 8], data[position + 8:position + 8 + length]
        if kind == b'IHDR':
            header = body
        elif kind == b'IDAT':
            packed += body
        position += 12 + length
    width, height = int.from_bytes(header[:4], 'big'), int.from_bytes(header[4:8], 'big')
    if (header[8], header[9], header[12]) != (8, 6, 0):
        raise ValueError(f'{path}: only 8-bit RGBA PNGs that are not interlaced are read')
    raw, stride, rows, previous = zlib.decompress(packed), width * 4, [], bytearray(width * 4)
    for y in range(height):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        for x in range(stride):
            left = line[x - 4] if x >= 4 else 0
            up, corner = previous[x], previous[x - 4] if x >= 4 else 0
            if kind == 1:
                line[x] = (line[x] + left) & 255
            elif kind == 2:
                line[x] = (line[x] + up) & 255
            elif kind == 3:
                line[x] = (line[x] + (left + up) // 2) & 255
            elif kind == 4:
                estimate = left + up - corner
                a, b, c = abs(estimate - left), abs(estimate - up), abs(estimate - corner)
                line[x] = (line[x] + (left if a <= b and a <= c else up if b <= c else corner)) & 255
        rows.append(bytes(line))
        previous = line
    return width, height, rows


def size(path: str):
    """(width, height) of a PNG"""
    data = Path(path).read_bytes()
    if data[:8] != SIGNATURE or data[12:16] != b'IHDR':
        raise ValueError(f'{path}: not a PNG')
    return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')


@lru_cache(maxsize=None)
def band(path: str, threshold: int = 8):
    """(first row, one past the last row, height) of the rows where the picture's middle half is not transparent:
    the band a row's art fills, without the rounded ends' corners"""
    width, height, rows = _rows(Path(path))
    covered = [y for y, row in enumerate(rows)
               if any(row[x * 4 + 3] > threshold for x in range(width // 4, width - width // 4, max(1, width // 64)))]
    if not covered:
        raise ValueError(f'{path}: nothing but transparent pixels')
    return covered[0], covered[-1] + 1, height
