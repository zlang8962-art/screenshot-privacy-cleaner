"""Plain-language inspection summaries for the two local interfaces."""

from collections import Counter

FIELD_GROUPS = (
    ("设备与软件", {"Make": "设备厂商", "Model": "设备型号", "Software": "软件版本", "LensModel": "镜头型号"}),
    ("时间与位置", {"DateTimeOriginal": "原始时间", "DateTime": "修改时间",
                  "DateTimeDigitized": "数字化时间", "OffsetTimeOriginal": "原始时区",
                  "OffsetTime": "时区", "GPSLatitude": "纬度", "GPSLongitude": "经度",
                  "GPSInfo": "GPS 定位"}),
    ("身份与作者", {"ImageUniqueID": "图片唯一编号", "BodySerialNumber": "设备序列号",
                  "LensSerialNumber": "镜头序列号", "CameraOwnerName": "设备所有者",
                  "Artist": "作者", "Copyright": "版权"}),
)
VIVO_LABELS = {"scene": "截图场景", "mode": "截图模式", "category": "截图类别",
               "type": "截图类型", "version": "尾部格式版本"}
TEXT_LABELS = {"Author": "作者", "Title": "标题", "Description": "描述",
               "Creation Time": "创建时间", "Comment": "注释", "Software": "软件"}
BLOCK_LABELS = {
    "EXIF": "EXIF 元数据", "EXIF text profile": "EXIF 文本",
    "XMP": "XMP 元数据", "Extended XMP": "扩展 XMP",
    "Photoshop/IPTC": "IPTC 元数据", "IPTC text profile": "IPTC 元数据",
    "Photoshop resource": "Photoshop 资源",
    "Text": "PNG 文本", "Text profile": "PNG 文本配置", "Comment": "JPEG 注释",
    "vivo screenshot trailer": "vivo 截图附加信息", "Trailer": "文件结束后的附加数据",
    "Unknown ancillary chunk": "未识别的 PNG 附加块",
    "Unknown application segment": "未识别的 JPEG 应用段", "Ancillary metadata": "其他附加块",
    "ICC profile": "ICC 色彩配置", "Display metadata": "显示参数",
    "Adobe color transform": "Adobe 颜色变换", "JFIF": "JFIF 格式信息",
    "JFXX thumbnail": "JPEG 缩略图", "MPF": "JPEG 多图索引", "Animation": "PNG 动画数据",
}


def _block_items(blocks):
    grouped = Counter(BLOCK_LABELS.get(block["kind"], "其他附加块") for block in blocks)
    return [{"label": label, "value": f"{count} 个文件块"} for label, count in grouped.items()]


def _preview(text):
    return text if len(text) <= 108 else text[:105] + "…"


def inspection_overview(result):
    """Summarize the selected file without putting local values in the report."""
    image = result.get("before")
    notices = list(dict.fromkeys(filter(None, (
        result.get("error"), *result.get("clean_blockers", []), *result.get("notes", []),
    ))))
    pending, retained = [], []
    if image:
        for block in image["blocks"]:
            (retained if block["action"] == "keep" else pending).append(block)
    if result["status"] == "error" or not image:
        headline, tone = "检测未完成", "error"
    elif result.get("clean_blockers"):
        headline, tone = "检测完成 · 当前无法清理", "attention"
    elif pending:
        headline, tone = "发现可清理的附加信息", "attention"
    else:
        headline, tone = "未发现本工具可清理的附加信息", "clear"

    sections = []
    values = result.get("local_values", {}).get("before", [])
    exif = {item["name"][5:]: item["value"] for item in values if item["name"].startswith("EXIF ")}
    known = set(image.get("exif_fields_detected", [])) if image else set()
    # Coordinates are more specific than the generic GPS presence marker.
    if "GPSLatitude" in exif or "GPSLongitude" in exif:
        known.discard("GPSInfo")
    for title, labels in FIELD_GROUPS:
        items = [{"label": label, "value": _preview(exif.get(key) or "检测到")}
                 for key, label in labels.items() if key in exif or key in known]
        if items:
            sections.append({"title": title, "items": items})
    capture = [{"label": VIVO_LABELS[item["name"].rsplit(".", 1)[-1]], "value": _preview(item["value"])}
               for item in values if item["name"].startswith("com.vivo.smartshot.screenshot.")
               and item["name"].rsplit(".", 1)[-1] in VIVO_LABELS]
    if capture:
        capture.extend({"label": VIVO_LABELS["version"], "value": _preview(item["value"])}
                       for item in values if item["name"] == "version")
        sections.append({"title": "vivo 截图信息", "items": capture})
    texts = [{"label": TEXT_LABELS.get(item["name"][4:], item["name"]),
              "value": _preview(item["value"])}
             for item in values if item["name"].startswith("PNG ") or item["name"] == "JPEG 注释"]
    if texts:
        items = texts[:4]
        if len(texts) > 4:
            items.append({"label": "更多文本", "value": f"{len(texts) - 4} 项可在技术详情查看"})
        sections.append({"title": "文本与注释", "items": items})
    pending_items = _block_items(pending)
    if pending_items:
        sections.append({"title": "发现的附加信息", "items": pending_items})
    if retained:
        sections.append({"title": "保留的显示与格式信息", "items": _block_items(retained)})

    kinds = [item["label"] for item in pending_items]
    return {
        "headline": headline,
        "tone": tone,
        "pending": len(pending) if image else None,
        "retained": len(retained) if image else None,
        "facts": (f"{image['format']}  ·  {image['width']} × {image['height']}  ·  "
                  f"{image['bytes']:,} 字节") if image else "",
        "list_hint": "、".join(kinds[:3]) + (f" 等 {len(kinds)} 类" if len(kinds) > 3 else ""),
        "notices": notices,
        "sections": sections,
    }
