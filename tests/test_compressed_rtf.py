"""Распаковка PidTagRtfCompressed — пример из спецификации MS-OXRTFCP."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from compressed_rtf import decompress  # noqa: E402

# MS-OXRTFCP 3.1.3.1: сжатое «{\rtf1\ansi\ansicpg1252\pard hello world}\r\n»
SPEC_SAMPLE = bytes.fromhex(
    '2d0000002b0000004c5a4675f1c5c7a703000a00726370673132354232'
    '0af32068656c090020627705b06c647d0a800fa0')
SPEC_TEXT = rb'{\rtf1\ansi\ansicpg1252\pard hello world}' + b'\r\n'
UNCOMPRESSED = 0x414C454D  # 'MELA'


def test_decompresses_specification_sample():
    assert decompress(SPEC_SAMPLE) == SPEC_TEXT


def test_uncompressed_variant_is_returned_as_is():
    body = rb'{\rtf1 plain}'
    header = struct.pack('<IIII', len(body) + 12, len(body), UNCOMPRESSED, 0)
    assert decompress(header + body) == body
