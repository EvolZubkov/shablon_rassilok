"""Картинки встречи в RTF для Outlook 2013."""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from compressed_rtf import decompress  # noqa: E402
from meeting_rtf import (  # noqa: E402
    display_widths, embed_pictures, jpeg_size, pack_uncompressed, png_size,
)


def _png(width: int, height: int) -> bytes:
    def chunk(kind, body):
        return (struct.pack('>I', len(body)) + kind + body
                + struct.pack('>I', zlib.crc32(kind + body) & 0xFFFFFFFF))
    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IEND', b'')


# Так Exchange пишет картинку в RTF, собранном из HTML.
EXCHANGE_RTF = (rb'{\rtf1\fromhtml1{\*\htmltag0 <img src="cid:a1" width="300">}'
                rb'\htmlrtf \pard\objattph  {\f2\htmlrtf0 }'
                rb'{\*\htmltag0 <img src="cid:b2">}\htmlrtf \objattph \htmlrtf0}')


def test_png_size_reads_header():
    assert png_size(_png(600, 200)) == (600, 200)
    assert png_size(b'not a png') is None


def test_display_widths_by_cid():
    html = '<img src="cid:a1" alt="x" width="300"><IMG width=40 src="cid:b2"><img src="cid:c3">'
    assert display_widths(html) == {'a1': 300, 'b2': 40}


def test_every_placeholder_gets_its_own_picture():
    pictures = {'a1': _png(600, 200), 'b2': _png(10, 10)}
    rtf, replaced = embed_pictures(EXCHANGE_RTF, pictures, {'a1': 300})
    assert replaced == 2
    assert rb'\objattph' not in rtf
    first, second = rtf.split(rb'{\pict')[1:]
    # 300 px в письме = 4500 twips, высота — по пропорциям картинки
    assert rb'\picw600\pich200\picwgoal4500\pichgoal1500' in first
    assert pictures['a1'].hex().encode()[:32] in first
    assert rb'\picwgoal150\pichgoal150' in second


def _jpeg(width: int, height: int) -> bytes:
    app0 = b'\xff\xe0' + struct.pack('>H', 16) + b'JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00'
    sof0 = b'\xff\xc0' + struct.pack('>HBHHB', 11, 8, height, width, 1) + b'\x01\x11\x00'
    return b'\xff\xd8' + app0 + sof0 + b'\xff\xd9'


def test_jpeg_size_reads_frame_header():
    assert jpeg_size(_jpeg(320, 180)) == (320, 180)
    assert jpeg_size(_png(10, 10)) is None
    assert jpeg_size(b'\xff\xd8\xff') is None


def test_jpeg_picture_embedded_as_jpegblip():
    rtf, replaced = embed_pictures(EXCHANGE_RTF, {'a1': _jpeg(600, 300)}, {'a1': 300})
    assert replaced == 1
    assert rb'{\pict\jpegblip\picw600\pich300\picwgoal4500\pichgoal2250' in rtf


def test_unknown_or_non_png_picture_keeps_placeholder():
    rtf, replaced = embed_pictures(EXCHANGE_RTF, {'a1': b'GIF89a...'})
    assert replaced == 0
    assert rtf == EXCHANGE_RTF


def test_packed_value_unpacks_back():
    assert decompress(pack_uncompressed(EXCHANGE_RTF)) == EXCHANGE_RTF
