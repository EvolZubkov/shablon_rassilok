"""compressed_rtf.py — распаковка PidTagRtfCompressed (формат LZFu, MS-OXRTFCP).

Нужна для диагностики: Outlook 2013 показывает встречи по RTF-версии текста.
"""
import struct

_PREBUF = (rb'{\rtf1\ansi\mac\deff0\deftab720{\fonttbl;}{\f0\fnil \froman '
           rb'\fswiss \fmodern \fscript \fdecor MS Sans SerifSymbolArialTimes New '
           rb'RomanCourier{\colortbl\red0\green0\blue0' + b'\r\n'
           + rb'\par \pard\plain\f0\fs20\b\i\u\tab\tx')
_COMPRESSED = 0x75465A4C    # 'LZFu'
_UNCOMPRESSED = 0x414C454D  # 'MELA'
_HEADER = 16
_DICT_SIZE = 4096


def decompress(data: bytes) -> bytes:
    """RTF из значения свойства 0x1009."""
    if len(data) < _HEADER:
        raise ValueError('Слишком короткие данные RTF')
    comp_size, raw_size, comp_type, _crc = struct.unpack('<IIII', data[:_HEADER])
    if comp_type == _UNCOMPRESSED:
        return data[_HEADER:_HEADER + raw_size]
    if comp_type != _COMPRESSED:
        raise ValueError(f'Неизвестный формат RTF: {comp_type:#x}')

    window = bytearray(_DICT_SIZE)
    window[:len(_PREBUF)] = _PREBUF
    write = len(_PREBUF)
    out = bytearray()
    pos, end = _HEADER, min(len(data), comp_size + 4)
    while pos < end:
        control = data[pos]
        pos += 1
        for bit in range(8):
            if pos >= end:
                break
            if control & (1 << bit):
                ref = (data[pos] << 8) | data[pos + 1]
                pos += 2
                offset, length = ref >> 4, (ref & 0xF) + 2
                if offset == write:
                    return bytes(out)
                for i in range(length):
                    byte = window[(offset + i) % _DICT_SIZE]
                    out.append(byte)
                    window[write] = byte
                    write = (write + 1) % _DICT_SIZE
            else:
                byte = data[pos]
                pos += 1
                out.append(byte)
                window[write] = byte
                write = (write + 1) % _DICT_SIZE
    return bytes(out)
