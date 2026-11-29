"""File-backed bridge from the Android app to the shared container parser."""

import json
from pathlib import Path

from screenshot_cleaner.containers import ImageError, MAX_BYTES, parse
from screenshot_cleaner.metadata import readable_values
from screenshot_cleaner.overview import inspection_overview


def summarize(rows_json):
    return json.dumps([inspection_overview(row) for row in json.loads(rows_json)], ensure_ascii=False)


def inspect(input_path, output_path, clean, strip_icc, local_details=False):
    result = {"status": "error", "output": None, "before": None, "after": None,
              "verification": None, "clean_blockers": [], "notes": []}
    try:
        with Path(input_path).open("rb") as source:
            data = source.read(MAX_BYTES + 1)
        before = parse(data, strip_icc=strip_icc)
        result["before"] = before.report(len(data))
        if local_details:
            result["local_values"] = {"before": readable_values(data, before)}
        result["clean_blockers"] = sorted(before.blockers)
        result["exif_count"] = len(before.exif_spans)
        if not clean:
            result["status"] = "inspected"
        else:
            candidate = before.cleaned_bytes(data)
            after = parse(candidate, strip_icc=strip_icc)
            result["after"] = after.report(len(candidate))
            if local_details:
                result["local_values"]["after"] = readable_values(candidate, after)
            verified = {
                "decoded_input": False,
                "decoded_output": False,
                "decoded_pixels_identical": False,
                "coded_image_identical": before.image_digest == after.image_digest,
                "removable_blocks_absent": not after.edits and not after.blockers and not after.exif_spans,
            }
            result["verification"] = verified
            if not verified["coded_image_identical"] or not verified["removable_blocks_absent"]:
                raise ImageError("清理后编码数据或元数据复核未通过")
            with Path(output_path).open("wb") as output:
                output.write(candidate)
            result["status"] = "copied" if candidate == data else "cleaned"
    except ImageError as exc:
        result["error"] = str(exc)
    except OSError:
        result["error"] = "无法读取输入或写入本地验证缓存"
    return json.dumps(result, ensure_ascii=False)
