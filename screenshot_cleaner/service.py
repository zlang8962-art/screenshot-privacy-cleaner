"""File-level processing, reporting, and no-overwrite output."""

import json
import os
from pathlib import Path
from secrets import token_hex
import tempfile

from . import __version__
from .containers import ImageError, MAX_BYTES, parse
from .metadata import readable_values
from .verify import exif_fields, pixel_digest

EXTENSIONS = {".jpg", ".jpeg", ".png"}


def inputs(paths):
    """Expand just the top level of folders, preserving the user's selection order."""
    seen = set()
    for item in map(Path, paths):
        candidates = (sorted((p for p in item.iterdir()
                              if p.suffix.lower() in EXTENSIONS and p.is_file()),
                             key=lambda p: (p.name.casefold(), p.name))
                      if item.is_dir() else [item])
        for path in candidates:
            key = path.resolve()
            if key not in seen:
                seen.add(key)
                yield path


def _stage_write(directory, data, destinations):
    """Publish a completed file only into an unused name on the same filesystem."""
    with tempfile.NamedTemporaryFile(dir=directory, prefix=".screenshot-cleaner-",
                                     suffix=".tmp", delete=False) as pending:
        staging = Path(pending.name)
        try:
            pending.write(data)
            pending.flush()
            os.fsync(pending.fileno())
        except BaseException:
            pending.close()
            staging.unlink(missing_ok=True)
            raise
    try:
        for destination in destinations:
            try:
                if os.name == "nt":
                    os.rename(staging, destination)
                else:
                    os.link(staging, destination)
                return destination
            except FileExistsError:
                continue
        raise FileExistsError("没有可用的输出文件名，或报告文件已存在")
    finally:
        staging.unlink(missing_ok=True)


def _copy_path(source, output_dir, format_name, data):
    directory = Path(output_dir) if output_dir is not None else source.parent / "cleaned"
    directory.mkdir(parents=True, exist_ok=True)
    suffix = ".png" if format_name == "PNG" else ".jpg"
    destinations = (directory / f"image-{token_hex(8)}{suffix}" for _ in range(32))
    return _stage_write(directory, data, destinations)


def process(source, *, clean=False, output_dir=None, strip_icc=False, local_details=False):
    source = Path(source)
    result = {"input": source.name, "status": "error", "output": None,
              "before": None, "after": None, "verification": None}
    output_phase = False
    try:
        if not source.is_file():
            raise ImageError("找不到可读取的普通文件")
        with source.open("rb") as handle:
            data = handle.read(MAX_BYTES + 1)
        before = parse(data, strip_icc=strip_icc)
        result["before"] = before.report(len(data))
        values = readable_values(data, before) if local_details else None
        if local_details:
            result["local_values"] = {"before": values}
        names, exif_blockers, notes = exif_fields(data, before, values=values)
        result["before"]["exif_fields_detected"] = names
        result["clean_blockers"] = sorted(before.blockers | set(exif_blockers))
        result["notes"] = notes
        if not clean:
            result["status"] = "inspected"
            return result
        if result["clean_blockers"]:
            raise ImageError("；".join(result["clean_blockers"]))

        cleaned = before.cleaned_bytes(data)
        after = parse(cleaned, strip_icc=strip_icc)
        result["after"] = after.report(len(cleaned))
        values = readable_values(cleaned, after) if local_details else None
        if local_details:
            result["local_values"]["after"] = values
        residual_fields, _, _ = exif_fields(cleaned, after, values=values)
        result["after"]["exif_fields_detected"] = residual_fields
        verification = {
            "decoded_input": False,
            "decoded_output": False,
            "coded_image_identical": before.image_digest == after.image_digest,
            "decoded_pixels_identical": False,
            "removable_blocks_absent": not after.edits and not after.blockers and not residual_fields,
        }
        result["verification"] = verification
        if not verification["coded_image_identical"] or not verification["removable_blocks_absent"]:
            raise ImageError("清理后编码数据或元数据复核未通过")
        before_pixels = pixel_digest(data, before)
        verification["decoded_input"] = True
        after_pixels = pixel_digest(cleaned, after)
        verification["decoded_output"] = True
        verification["decoded_pixels_identical"] = before_pixels == after_pixels
        if not verification["decoded_pixels_identical"]:
            raise ImageError("解码颜色模式或像素样本发生变化")

        output_phase = True
        destination = _copy_path(source, output_dir, before.format, cleaned)
        result["output"] = destination.name
        result["status"] = "copied" if cleaned == data else "cleaned"
    except ImageError as exc:
        result["error"] = str(exc)
    except (OSError, RuntimeError) as exc:
        stage = "无法写出副本" if output_phase else "无法读取输入"
        result["error"] = f"{stage}（{exc.__class__.__name__}）"
    return result


def batch_report(results, *, clean, strip_icc):
    files = []
    for index, row in enumerate(results, start=1):
        entry = dict(row, input=f"image-{index:03d}")
        entry.pop("local_values", None)
        files.append(entry)
    return {
        "schema_version": 2,
        "tool_version": __version__,
        "operation": "clean" if clean else "inspect",
        "icc_policy": "strip" if strip_icc else "preserve",
        "files": files,
    }


def report_json(report):
    return (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def save_report(path, report):
    path = Path(path)
    _stage_write(path.parent, report_json(report), [path])
