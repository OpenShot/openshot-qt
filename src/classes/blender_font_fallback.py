"""Build a single outline face when Qt cannot provide the original font file."""
from array import array
import struct
import sys


def _checksum(data):
    """OpenType sums padded tables as unsigned big-endian words."""
    words = array("I", data)
    if sys.byteorder == "little":
        words.byteswap()
    return sum(words) & 0xffffffff


def standalone_face(raw):
    """Fallback for Qt backends that only expose individual OpenType tables."""
    tags = ("head hhea maxp OS/2 hmtx cmap loca glyf name post cvt fpgm prep gasp "
            "CFF CFF2 VORG BASE GDEF GPOS GSUB JSTF MATH kern vhea vmtx VVAR "
            "avar cvar fvar gvar HVAR MVAR STAT").split()
    tables = {}
    for tag in tags:
        tag = tag.ljust(4)  # OpenType tags are four bytes, space-padded.
        data = bytes(raw.fontTable(tag))
        if data:
            tables[tag] = data
    if not {"head", "hhea", "maxp", "hmtx", "cmap", "name", "post"} <= tables.keys():
        return None
    cff = "CFF " in tables or "CFF2" in tables
    if not cff and not {"glyf", "loca"} <= tables.keys():
        return None

    # The head checksum is calculated with checkSumAdjustment set to zero.
    head = tables["head"]
    if len(head) < 54:
        return None
    tables["head"] = head[:8] + bytes(4) + head[12:]
    count = len(tables)
    exponent = count.bit_length() - 1
    span = 16 << exponent
    header = struct.pack(">4s4H", b"OTTO" if cff else b"\x00\x01\x00\x00",
                         count, span, exponent, count * 16 - span)
    directory = bytearray(header)
    offset = len(header) + count * 16
    payload = bytearray()
    total = 0
    for tag, data in sorted(tables.items()):
        if tag == "head":
            adjustment = len(payload) + 8
        padded = data + bytes(-len(data) % 4)
        checksum = _checksum(padded)
        total += checksum
        directory.extend(struct.pack(">4sIII", tag.encode("ascii"), checksum, offset, len(data)))
        payload.extend(padded)
        offset += len(padded)
    # The OpenType specification requires this checksum for the whole file.
    correction = (0xB1B0AFBA - total - _checksum(directory)) & 0xffffffff
    struct.pack_into(">I", payload, adjustment, correction)
    return directory + payload
