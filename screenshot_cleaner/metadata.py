"""Bounded text values for the local image details view."""

import zlib

from .containers import vivo_screenshot_metadata
from .xmp import MAX_PACKET, png_text_payload

MAX_VALUES = 96
MAX_VALUE_CHARS = 512


def text_value(value):
    if isinstance(value, bytes):
        return f"二进制数据（{len(value)} 字节）"
    if isinstance(value, (tuple, list)):
        tail = " …" if len(value) > 16 else ""
        value = ", ".join(text_value(item) for item in value[:16]) + tail
    else:
        value = str(value)
    if len(value) > MAX_VALUE_CHARS:
        value = value[:MAX_VALUE_CHARS] + " …（已截断）"
    return "".join(char if char.isprintable() else " " for char in value)


def readable_values(data, container):
    """Extract recognized text without including it in exported reports."""
    result = []
    view = memoryview(data)
    for block in container.blocks:
        if len(result) >= MAX_VALUES:
            result.append({"name": "显示上限", "value": "其余字段请参考附加块列表"})
            break
        start, end = block.offset, block.offset + block.byte_count
        if block.kind == "vivo screenshot trailer":
            result.extend({"name": name, "value": text_value(value)}
                          for name, value in vivo_screenshot_metadata(view[start:end]).items())
        elif block.marker in ("tEXt", "iTXt", "zTXt") and block.kind == "Text":
            key, delimiter, _ = data[start + 8:min(start + 88, end - 4)].partition(b"\0")
            if not delimiter or not 0 < len(key) < 80:
                continue
            payload_start = start + 9 + len(key)
            if end - 4 - payload_start > MAX_PACKET:
                value = "文本超过读取上限"
            else:
                try:
                    payload = png_text_payload(block.marker.encode("ascii"), data[payload_start:end - 4])
                    encoding = "utf-8" if block.marker == "iTXt" else "latin-1"
                    value = text_value(payload[:MAX_VALUE_CHARS * 4].decode(encoding, errors="replace"))
                except (ValueError, zlib.error):
                    value = "文本无法解析"
            result.append({"name": f"PNG {text_value(key.decode('latin-1'))}", "value": value})
        elif block.kind == "Comment":
            marker = data.find(b"\xfe", start, end)
            if marker != -1:
                value = data[marker + 3:min(end, marker + 3 + MAX_VALUE_CHARS * 4)]
                result.append({"name": "JPEG 注释", "value": text_value(value.decode("utf-8", errors="replace"))})
    return result
