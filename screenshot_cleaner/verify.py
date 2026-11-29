"""Desktop decoder checks. The container code can also use a mobile decoder."""

from hashlib import sha256
from io import BytesIO
import struct
import warnings
import zlib

from PIL import ExifTags, Image, ImageFile

from .containers import ImageError
from .metadata import MAX_VALUES, text_value

IFD_FIELDS = {
    0x010E: "ImageDescription", 0x010F: "Make", 0x0110: "Model",
    0x0112: "Orientation", 0x0131: "Software", 0x0132: "DateTime",
    0x013B: "Artist", 0x8298: "Copyright", 0x8825: "GPSInfo",
}
EXIF_FIELDS = {
    0x9003: "DateTimeOriginal", 0x9004: "DateTimeDigitized", 0x9010: "OffsetTime",
    0x9011: "OffsetTimeOriginal", 0x9012: "OffsetTimeDigitized", 0x927C: "MakerNote",
    0x9286: "UserComment", 0x9290: "SubSecTime", 0x9291: "SubSecTimeOriginal",
    0x9292: "SubSecTimeDigitized", 0xA420: "ImageUniqueID", 0xA430: "CameraOwnerName",
    0xA431: "BodySerialNumber", 0xA435: "LensSerialNumber",
}


def exif_fields(data, container, *, values=None):
    """Report field names and display readable values when requested by the GUI."""
    names, blockers, notes = set(), set(), set()
    for start, end in container.exif_spans:
        exif = Image.Exif()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                exif.load(data[start:end])
                orientation = exif.get(0x0112)
                if type(orientation) is int and orientation == 0:
                    notes.add("EXIF 方向值为 0，标准未定义此值对应的旋转或翻转")
                elif orientation not in (None, 1):
                    blockers.add("EXIF 方向不是默认值，移除可能改变显示方向")
                names.update(IFD_FIELDS[tag] for tag in exif if tag in IFD_FIELDS)
                nested = exif.get_ifd(0x8769) if 0x8769 in exif else {}
                names.update(EXIF_FIELDS[tag] for tag in nested if tag in EXIF_FIELDS)
                if values is not None:
                    append_exif_values(values, exif, ExifTags.TAGS)
                    append_exif_values(values, nested, ExifTags.TAGS)
                    gps = exif.get_ifd(0x8825) if 0x8825 in exif else {}
                    append_exif_values(values, gps, ExifTags.GPSTAGS)
            except (OSError, ValueError, TypeError, SyntaxError, IndexError, KeyError, struct.error):
                notes.add("部分 EXIF 无法解析，字段清单可能不完整")
            if caught:
                notes.add("部分 EXIF 无法解析，字段清单可能不完整")
    return sorted(names), sorted(blockers), sorted(notes)


def append_exif_values(values, tags, tag_names):
    for tag in tags:
        if tag in {0x8769, 0x8825, 0xA005}:
            continue
        if len(values) >= MAX_VALUES:
            if len(values) == MAX_VALUES:
                values.append({"name": "显示上限", "value": "其余字段请参考附加块列表"})
            return
        try:
            value = text_value(tags[tag])
        except (KeyError, ValueError, TypeError, IndexError, struct.error):
            value = "字段值无法解析"
        name = tag_names.get(tag, f"标签 0x{tag:04X}")
        values.append({"name": f"EXIF {name}", "value": value})


def pixel_digest(data, container):
    """Fully decode and hash native samples in strips, with palette alpha applied."""
    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise ImageError("当前图像解码器配置允许截断图片，无法执行严格验证")
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=[container.format]) as image:
                if image.size != container.size:
                    raise ImageError("解码尺寸与容器尺寸不一致")
                if getattr(image, "n_frames", 1) != 1:
                    raise ImageError("解码器识别出多帧图像")
                image.load()
                digest = sha256()
                rows = max(1, 1_048_576 // (image.width * 8))
                for top in range(0, image.height, rows):
                    with image.crop((0, top, image.width, min(top + rows, image.height))) as strip:
                        if image.mode == "P":
                            with strip.convert("RGBA") as rgba:
                                digest.update(rgba.tobytes())
                        else:
                            digest.update(strip.tobytes())
                # Pillow can recover silently from some damaged JPEGs. Treat the
                # warnings it does expose as a reason to withhold the output.
                if any("corrupt" in str(item.message).lower() for item in caught):
                    raise ImageError("解码器报告图像数据损坏")
                return image.mode, digest.digest()
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, OverflowError, IndexError,
            struct.error, zlib.error,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        if isinstance(exc, ImageError):
            raise
        raise ImageError("图像解码失败") from exc
