"""Read only the XMP properties needed to protect display orientation."""

import re
import struct
from xml.etree import ElementTree
import zlib

MAX_PACKET = 1024 * 1024
MAX_BATCH = 4 * MAX_PACKET
ORIENTATION = "{http://ns.adobe.com/tiff/1.0/}Orientation"
ROTATES = "XMP 方向会旋转或翻转画面，已停止清理"
UNREADABLE = "XMP 方向无法可靠确认，已停止清理"


class _NoDtd(ElementTree.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("XMP DTD is unsupported")


def png_text_payload(kind, payload):
    if kind == b"tEXt":
        return payload
    if kind == b"iTXt":
        if len(payload) < 2 or payload[0] not in (0, 1) or payload[1] != 0:
            raise ValueError("Invalid iTXt compression header")
        compressed = payload[0]
        parts = payload[2:].split(b"\x00", 2)
        if len(parts) != 3:
            raise ValueError("Invalid iTXt text header")
        payload = parts[2]
        if not compressed:
            return payload
    else:
        if not payload.startswith(b"\x00"):
            raise ValueError("Invalid zTXt compression header")
        payload = payload[1:]
    inflater = zlib.decompressobj()
    packet = inflater.decompress(payload, MAX_PACKET + 1)
    if len(packet) > MAX_PACKET or not inflater.eof or inflater.unused_data:
        raise ValueError("Invalid or oversized compressed XMP")
    return packet


class OrientationCheck:
    def __init__(self, blockers):
        self.blockers = blockers
        self.remaining = MAX_BATCH
        self.extensions = {}

    def _reserve(self, size):
        if not 0 < size <= min(MAX_PACKET, self.remaining):
            raise ValueError("Invalid XMP packet size")
        self.remaining -= size

    def _orientation(self, value):
        value = value.strip()
        if value in ("2", "3", "4", "5", "6", "7", "8"):
            self.blockers.add(ROTATES)
        elif value != "1":
            self.blockers.add(UNREADABLE)

    def packet(self, data):
        if UNREADABLE in self.blockers:
            return
        try:
            self._check_packet(data)
        except (ElementTree.ParseError, LookupError, ValueError):
            self.blockers.add(UNREADABLE)

    def _check_packet(self, data):
        self._reserve(len(data))
        root = ElementTree.fromstring(data, parser=ElementTree.XMLParser(target=_NoDtd()))
        for node in root.iter():
            if ORIENTATION in node.attrib:
                self._orientation(node.attrib[ORIENTATION])
            if node.tag == ORIENTATION:
                self._orientation((node.text or "") if len(node) == 0 else "")

    def png(self, kind, payload, key):
        if UNREADABLE in self.blockers:
            return
        try:
            if len(payload) > MAX_PACKET + 1024:
                raise ValueError("Oversized PNG XMP")
            keyword, sep, data = bytes(payload).partition(b"\x00")
            if not sep or keyword != key:
                raise ValueError("Missing PNG XMP text delimiter")
            packet = png_text_payload(kind, data)
            if keyword.lower() == b"raw profile type xmp":
                profile = packet.strip().split(None, 2)
                if len(profile) != 3 or profile[0].lower() != b"xmp" or not profile[1].isdigit():
                    raise ValueError("Invalid raw XMP profile")
                packet = bytes.fromhex(profile[2].decode("ascii"))
                if profile[1].lstrip(b"0") != str(len(packet)).encode("ascii"):
                    raise ValueError("Invalid raw XMP profile length")
            self.packet(packet)
        except (ValueError, zlib.error):
            self.blockers.add(UNREADABLE)

    def extended(self, data):
        if UNREADABLE in self.blockers:
            return
        try:
            guid = data[:32].upper()
            if len(data) <= 40 or not re.fullmatch(rb"[0-9A-F]{32}", guid):
                raise ValueError("Invalid extended XMP header")
            length, offset = struct.unpack_from(">II", data, 32)
            chunk = data[40:]
            if not 0 < length <= MAX_PACKET or offset + len(chunk) > length:
                raise ValueError("Invalid extended XMP range")
            self._reserve(len(chunk))
            expected, chunks = self.extensions.setdefault(guid, (length, {}))
            if expected != length or offset in chunks:
                raise ValueError("Conflicting extended XMP chunks")
            chunks[offset] = chunk
        except ValueError:
            self.blockers.add(UNREADABLE)

    def finish(self):
        for length, chunks in self.extensions.values():
            if UNREADABLE in self.blockers:
                return
            offset = 0
            for start in sorted(chunks):
                if start != offset:
                    self.blockers.add(UNREADABLE)
                    return
                offset += len(chunks[start])
            if offset != length:
                self.blockers.add(UNREADABLE)
                return
            self.remaining += length  # The individual chunks have already used this budget.
            self.packet(b"".join(chunks[start] for start in sorted(chunks)))
