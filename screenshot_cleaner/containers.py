"""JPEG/PNG container handling with no file I/O or third-party dependencies."""

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
import re
import struct
import zlib

from .xmp import OrientationCheck

MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 32_000_000
MAX_BLOCKS = 16_384
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8"
XMP = b"http://ns.adobe.com/xap/1.0/\x00"
EXTENDED_XMP = b"http://ns.adobe.com/xmp/extension/\x00"
PHOTOSHOP = b"Photoshop 3.0\x00"
JFIF = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
VIVO_HINT = re.compile(rb"(?<![a-z0-9])(?:vivo|originos|funtouch(?: ?os)?)(?![a-z0-9])", re.I)
VIVO_SCREENSHOT_PREFIX = "com.vivo.smartshot.screenshot."
VIVO_SCREENSHOT_KEYS = ("scene", "mode", "category", "type")
VIVO_JSON_LIMIT = 16 * 1024
PNG_TYPES = {
    0: (1, {1, 2, 4, 8, 16}),
    2: (3, {8, 16}),
    3: (1, {1, 2, 4, 8}),
    4: (2, {8, 16}),
    6: (4, {8, 16}),
}
PNG_COLOR = {b"cHRM": 32, b"gAMA": 4, b"sRGB": 1, b"cICP": 4, b"mDCV": 24, b"cLLI": 8}
PNG_TEXT = {b"tEXt", b"iTXt", b"zTXt"}
PNG_ANIMATION = {b"acTL", b"fcTL", b"fdAT"}
JPEG_FRAME = {0xC0, 0xC1, 0xC2}
JPEG_CODING = JPEG_FRAME | {0xC4, 0xDB, 0xDD, 0xDA}


class ImageError(ValueError):
    """A format, safety limit, or verification failure safe to report."""


@dataclass(frozen=True)
class Block:
    marker: str
    kind: str
    offset: int
    byte_count: int
    action: str
    vivo_text_hint: bool
    fields: tuple[str, ...] = ()


@dataclass
class Container:
    format: str
    size: tuple[int, int] = (0, 0)
    blocks: list[Block] = field(default_factory=list)
    exif_spans: list[tuple[int, int]] = field(default_factory=list)
    edits: list[tuple[int, int, bytes]] = field(default_factory=list)
    blockers: set[str] = field(default_factory=set)
    image_digest: bytes = b""

    def record(self, marker, kind, start, end, payload, *, action="remove", replacement=b"", fields=()):
        self.blocks.append(Block(marker, kind, start, end - start, action,
                                 bool(VIVO_HINT.search(payload)), fields))
        if action != "keep":
            self.edits.append((start, end, replacement))

    def report(self, size_bytes):
        reported_blocks = []
        for block in self.blocks:
            item = asdict(block)
            if block.fields:
                item["fields"] = list(block.fields)
            else:
                del item["fields"]
            reported_blocks.append(item)
        return {
            "format": self.format,
            "width": self.size[0],
            "height": self.size[1],
            "bytes": size_bytes,
            "metadata_summary": {
                "to_remove_or_normalize": len(self.edits),
                "retained": len(self.blocks) - len(self.edits),
            },
            "blocks": reported_blocks,
        }

    def cleaned_bytes(self, data):
        if self.blockers:
            raise ImageError("；".join(sorted(self.blockers)))
        if not self.edits:
            return data
        view = memoryview(data)
        pieces = []
        position = 0
        for start, end, replacement in self.edits:
            pieces.extend((view[position:start], replacement))
            position = end
        pieces.append(view[position:])
        return b"".join(pieces)


def parse(data: bytes, *, strip_icc: bool = False) -> Container:
    if len(data) > MAX_BYTES:
        raise ImageError("超过单文件 64 MiB 上限")
    if data.startswith(JPEG_MAGIC):
        return _parse_jpeg(data, strip_icc)
    if data.startswith(PNG_MAGIC):
        return _parse_png(data, strip_icc)
    raise ImageError("文件头不是支持的 JPEG 或 PNG")


def _check_dimensions(width, height):
    if width < 1 or height < 1 or width * height > MAX_PIXELS:
        raise ImageError("图像尺寸无效或超过 3200 万像素上限")


def _iptc_present(payload):
    pos = len(PHOTOSHOP)
    while pos + 12 <= len(payload) and payload[pos:pos + 4] == b"8BIM":
        resource_id = int.from_bytes(payload[pos + 4:pos + 6], "big")
        name_bytes = 1 + payload[pos + 6]
        size_pos = pos + 6 + name_bytes + (name_bytes % 2)
        if size_pos + 4 > len(payload):
            break
        size = int.from_bytes(payload[size_pos:size_pos + 4], "big")
        pos = size_pos + 4 + size + (size % 2)
        if pos > len(payload):
            break
        if resource_id == 0x0404:
            return True
    return False


def _jpeg_app(result, marker, start, end, payload_start, data, strip_icc, orientation):
    payload = data[payload_start:end]
    name = "COM" if marker == 0xFE else f"APP{marker - 0xE0}"
    action, replacement = "remove", b""
    if marker == 0xFE:
        kind = "Comment"
    elif marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
        kind = "EXIF"
        result.exif_spans.append((payload_start + 6, end))
    elif marker == 0xE1 and payload.startswith(XMP):
        kind = "XMP"
        orientation.packet(payload[len(XMP):])
    elif marker == 0xE1 and payload.startswith(EXTENDED_XMP):
        kind = "Extended XMP"
        orientation.extended(payload[len(EXTENDED_XMP):])
    elif marker == 0xED and payload.startswith(PHOTOSHOP):
        kind = "Photoshop/IPTC" if _iptc_present(payload) else "Photoshop resource"
    elif marker == 0xE2 and payload.startswith(b"MPF\x00"):
        kind = "MPF"
        result.blockers.add("JPEG 含 MPF 索引，可能有其他画面或 HDR 增益图")
    elif marker == 0xE2 and payload.startswith(b"ICC_PROFILE\x00") and len(payload) >= 14:
        kind = "ICC profile"
        action = "remove" if strip_icc else "keep"
    elif marker == 0xE0 and payload.startswith(b"JFIF\x00") and len(payload) >= 14:
        kind = "JFIF"
        action = "keep" if payload == JFIF else "normalize"
        replacement = b"\xff\xe0\x00\x10" + JFIF
    elif marker == 0xE0 and payload.startswith(b"JFXX\x00"):
        kind = "JFXX thumbnail"
    elif marker == 0xEE and payload.startswith(b"Adobe") and len(payload) >= 12 and payload[11] <= 2:
        kind = "Adobe color transform"
        action = "keep" if len(payload) == 12 else "normalize"
        replacement = b"\xff\xee\x00\x0e" + payload[:12]
    else:
        kind = "Unknown application segment"
    result.record(name, kind, start, end, payload, action=action, replacement=replacement)


def _jpeg_scan_end(data, pos):
    while (start := data.find(b"\xff", pos)) != -1:
        pos = start + 1
        while pos < len(data) and data[pos] == 0xFF:
            pos += 1
        if pos == len(data):
            break
        marker = data[pos]
        if marker != 0 and not 0xD0 <= marker <= 0xD7:
            return start
        pos += 1
    raise ImageError("JPEG 扫描数据缺少结束标记")


def vivo_screenshot_metadata(tail):
    if tail[:5] != b"vivo{":
        return {}
    candidate, delimiter, _ = bytes(tail[4:4 + VIVO_JSON_LIMIT]).partition(b"\0")
    if not delimiter:
        return {}
    try:
        metadata = json.loads(candidate)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(metadata, dict):
        return {}
    names = [VIVO_SCREENSHOT_PREFIX + key for key in VIVO_SCREENSHOT_KEYS]
    detected = tuple(name for name in names if isinstance(metadata.get(name), str))
    if VIVO_SCREENSHOT_PREFIX + "scene" not in detected or len(detected) < 2:
        return {}
    fields = {name: metadata[name] for name in detected}
    if type(metadata.get("version")) is int:
        fields["version"] = metadata["version"]
    return fields


def _parse_jpeg(data, strip_icc):
    result = Container("JPEG")
    orientation = OrientationCheck(result.blockers)
    view = memoryview(data)
    digest = sha256(JPEG_MAGIC)
    offset, scans = 2, 0
    for _ in range(MAX_BLOCKS):
        start = offset
        if offset >= len(data) or data[offset] != 0xFF:
            raise ImageError("JPEG 标记缺失或位置无效")
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset >= len(data):
            raise ImageError("JPEG 标记不完整")
        marker = data[offset]
        offset += 1
        if marker == 0xD9:
            if scans == 0:
                raise ImageError("JPEG 在任何图像扫描前已结束")
            digest.update(b"\xff\xd9")
            result.image_digest = digest.digest()
            if offset < len(data):
                tail = view[offset:]
                fields = tuple(vivo_screenshot_metadata(tail))
                kind = "vivo screenshot trailer" if fields else "Trailer"
                result.record("EOI+", kind, offset, len(data), tail, fields=fields)
            orientation.finish()
            return result
        is_app = 0xE0 <= marker <= 0xEF or marker == 0xFE
        if not is_app and marker not in JPEG_CODING:
            raise ImageError(f"此 JPEG 使用未支持的标记 FF{marker:02X}")
        if offset + 2 > len(data):
            raise ImageError("JPEG 段长度字段不完整")
        length = int.from_bytes(view[offset:offset + 2], "big")
        end = offset + length
        if length < 2 or end > len(data):
            raise ImageError("JPEG 段长度越界")
        if is_app:
            _jpeg_app(result, marker, start, end, offset + 2, data, strip_icc, orientation)
        else:
            # Exclude formatting fill bytes but preserve every coding byte and restart marker.
            digest.update(view[offset - 2:end])
            if marker in JPEG_FRAME:
                if result.size != (0, 0) or length < 8:
                    raise ImageError("JPEG 帧头不完整或存在多个编码帧")
                height, width = struct.unpack_from(">HH", data, offset + 3)
                _check_dimensions(width, height)
                result.size = (width, height)
            elif marker == 0xDA:
                if result.size == (0, 0):
                    raise ImageError("JPEG 在帧头之前出现扫描")
                scans += 1
                scan_end = _jpeg_scan_end(data, end)
                digest.update(view[end:scan_end])
                end = scan_end
        offset = end
    raise ImageError("JPEG 段数过多")


def _png_inflate_size(width, height, bits, interlaced):
    if not interlaced:
        return height * (1 + (width * bits + 7) // 8)
    total = 0
    for x, y, dx, dy in ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
                         (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)):
        columns, rows = (width - x + dx - 1) // dx, (height - y + dy - 1) // dy
        if columns > 0 and rows > 0:
            total += rows * (1 + (columns * bits + 7) // 8)
    return total


def _validate_png_stream(view, spans, remaining):
    inflater = zlib.decompressobj()
    block_size = 65_536
    try:
        for start, end in spans:
            for pos in range(start, end, block_size):
                compressed = view[pos:min(pos + block_size, end)]
                while compressed:
                    decoded = inflater.decompress(compressed, min(block_size, remaining + 1))
                    remaining -= len(decoded)
                    if remaining < 0 or inflater.unused_data:
                        raise ImageError("PNG IDAT 串流包含多余数据")
                    compressed = inflater.unconsumed_tail
        if remaining or not inflater.eof:
            raise ImageError("PNG IDAT 串流不完整")
    except zlib.error as exc:
        raise ImageError("PNG IDAT 压缩数据无效") from exc


def _parse_png(data, strip_icc):
    result = Container("PNG")
    orientation = OrientationCheck(result.blockers)
    view = memoryview(data)
    digest = sha256(PNG_MAGIC)
    offset = len(PNG_MAGIC)
    spans = []
    color_chunks = set()
    palette = in_idat = transparency = False
    for index in range(MAX_BLOCKS):
        if offset + 12 > len(data):
            raise ImageError("PNG 块不完整或缺少 IEND")
        length, name = struct.unpack_from(">I4s", data, offset)
        start = offset + 8
        end = start + length + 4
        if length > 0x7FFFFFFF or end > len(data):
            raise ImageError("PNG 块长度越界")
        if not name.isalpha() or not 65 <= name[2] <= 90:
            raise ImageError("PNG 块标识无效")
        payload = view[start:end - 4]
        if zlib.crc32(view[offset + 4:end - 4]) != int.from_bytes(view[end - 4:end], "big"):
            raise ImageError(f"PNG {name.decode('ascii')} 校验和错误")
        if index == 0 and name != b"IHDR":
            raise ImageError("PNG 首个块不是 IHDR")
        if name == b"IHDR":
            if index != 0 or length != 13:
                raise ImageError("PNG IHDR 不合法或重复")
            width, height, depth, color, comp, filt, interlace = struct.unpack(">IIBBBBB", payload)
            _check_dimensions(width, height)
            if (color not in PNG_TYPES or depth not in PNG_TYPES[color][1]
                    or comp != 0 or filt != 0 or interlace not in (0, 1)):
                raise ImageError("PNG 编码参数无效")
            expected = _png_inflate_size(width, height, depth * PNG_TYPES[color][0], interlace)
            result.size = (width, height)
        elif name == b"PLTE":
            max_entries = (1 << depth) if color == 3 else 256
            if (palette or spans or transparency or color in (0, 4)
                    or length < 3 or length % 3 or length > 3 * max_entries):
                raise ImageError("PNG 调色板位置或长度无效")
            palette = True
            entries = length // 3
        elif name == b"IDAT":
            if (spans and not in_idat) or (color == 3 and not palette):
                raise ImageError("PNG IDAT 不连续或索引图缺少调色板")
            spans.append((start, end - 4))
        elif name == b"tRNS":
            valid_length = ((color == 0 and length == 2) or (color == 2 and length == 6)
                            or (color == 3 and palette and 1 <= length <= entries))
            if transparency or spans or not valid_length:
                raise ImageError("PNG 透明度块的位置或长度无效")
            transparency = True
        elif name == b"IEND":
            if length != 0 or not spans:
                raise ImageError("PNG IEND 无效或缺少 IDAT")
            digest.update(view[offset:end])
            result.image_digest = digest.digest()
            _validate_png_stream(view, spans, expected)
            if end < len(data):
                result.record("IEND+", "Trailer", end, len(data), view[end:])
            return result
        else:
            action = "remove"
            if not name[0] & 0x20:
                raise ImageError(f"PNG 使用未知关键块 {name.decode('ascii')}")
            if name == b"eXIf":
                kind = "EXIF"
                result.exif_spans.append((start, end - 4))
            elif name in PNG_TEXT:
                key = data[start:min(start + 80, end - 4)].partition(b"\x00")[0]
                kind = "XMP" if key == b"XML:com.adobe.xmp" else "Text"
                if key.startswith(b"Raw profile type "):
                    kind = {b"exif": "EXIF text profile", b"iptc": "IPTC text profile",
                            b"xmp": "XMP"}.get(key[17:].lower(), "Text profile")
                if kind == "XMP":
                    orientation.png(name, payload, key)
            elif name == b"iCCP":
                kind = "ICC profile"
                action = "remove" if strip_icc else "keep"
            elif name in PNG_COLOR or name in {b"sBIT", b"bKGD"}:
                if name == b"sBIT":
                    required = 3 if color == 3 else PNG_TYPES[color][0]
                elif name == b"bKGD":
                    required = {0: 2, 2: 6, 3: 1, 4: 2, 6: 6}[color]
                else:
                    required = PNG_COLOR[name]
                if name in color_chunks or spans or length != required:
                    raise ImageError(f"PNG {name.decode('ascii')} 显示块长度或位置无效")
                color_chunks.add(name)
                kind, action = "Display metadata", "keep"
            elif name in PNG_ANIMATION:
                kind, action = "Animation", "keep"
                result.blockers.add("APNG 含动画帧，首版仅处理静态图")
            elif name in {b"pHYs", b"tIME", b"hIST", b"sPLT", b"dSIG", b"caBX", b"oFFs"}:
                kind = "Ancillary metadata"
            else:
                kind = "Unknown ancillary chunk"
            result.record(name.decode("ascii"), kind, offset, end, payload, action=action)
        if name in {b"IHDR", b"PLTE", b"IDAT", b"tRNS"}:
            digest.update(view[offset:end])
        in_idat = name == b"IDAT"
        offset = end
    raise ImageError("PNG 块数过多")
