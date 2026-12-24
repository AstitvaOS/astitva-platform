"""Unpack an 8-bit RGB or RGBA PNG to raw pixels, so init needs no image decoder."""
import struct
import sys
import zlib
from pathlib import Path


def decode(data):
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('Not a PNG')
    pos, packed = 8, b''
    while pos < len(data):
        size, kind = struct.unpack('>I4s', data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + size]
        if kind == b'IHDR':
            width, height, depth, color, _, _, interlace = struct.unpack('>IIBBBBB', body)
        elif kind == b'IDAT':
            packed += body
        pos += size + 12
    if depth != 8 or color not in (2, 6) or interlace:
        raise ValueError('Need a non-interlaced 8-bit RGB or RGBA PNG')
    bpp = 3 if color == 2 else 4
    stride = width * bpp
    raw = zlib.decompress(packed)
    if len(raw) != (stride + 1) * height:
        raise ValueError('Wrong pixel data size')
    out, above = bytearray(), bytes(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        if kind > 4:
            raise ValueError('Unknown PNG filter')
        for i in range(stride if kind else 0):
            a = line[i - bpp] if i >= bpp else 0
            b, c = above[i], above[i - bpp] if i >= bpp else 0
            if kind == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                guess = a if pa <= pb and pa <= pc else b if pb <= pc else c
            else:
                guess = (0, a, b, (a + b) // 2)[kind]
            line[i] = (line[i] + guess) & 255
        out += line
        above = line
    return bytes(out)


if __name__ == '__main__':
    Path(sys.argv[2]).write_bytes(decode(Path(sys.argv[1]).read_bytes()))
