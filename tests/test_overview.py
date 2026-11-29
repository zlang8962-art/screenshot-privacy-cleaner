import json
import unittest

from screenshot_cleaner.overview import inspection_overview
from screenshot_cleaner.service import batch_report


class InspectionOverviewTests(unittest.TestCase):
    def test_promotes_readable_fields_and_separates_retained_color_profile(self):
        result = {
            "status": "inspected", "input": "local.png",
            "before": {
                "format": "PNG", "width": 1200, "height": 2640, "bytes": 4096,
                "exif_fields_detected": ["Model", "GPSInfo", "Artist"],
                "blocks": [
                    {"kind": "EXIF", "action": "remove"}, {"kind": "Text", "action": "remove"},
                    {"kind": "ICC profile", "action": "keep"}, {"kind": "Display metadata", "action": "keep"},
                ],
            },
            "local_values": {"before": [
                {"name": "EXIF Model", "value": "合成手机"},
                {"name": "PNG Author", "value": "合成作者"},
            ]},
        }
        view = inspection_overview(result)
        headings = {section["title"]: section["items"] for section in view["sections"]}
        self.assertEqual(view["tone"], "attention")
        self.assertEqual((view["pending"], view["retained"]), (2, 2))
        self.assertEqual(view["list_hint"], "EXIF 元数据、PNG 文本")
        self.assertEqual(headings["设备与软件"], [{"label": "设备型号", "value": "合成手机"}])
        self.assertEqual(headings["时间与位置"], [{"label": "GPS 定位", "value": "检测到"}])
        self.assertEqual(headings["文本与注释"], [{"label": "作者", "value": "合成作者"}])
        self.assertIn({"label": "ICC 色彩配置", "value": "1 个文件块"}, headings["保留的显示与格式信息"])
        report = json.dumps(batch_report([result], clean=False, strip_icc=False), ensure_ascii=False)
        self.assertNotIn("合成手机", report)
        self.assertNotIn("合成作者", report)

    def test_clear_and_unreadable_states_do_not_use_same_conclusion(self):
        image = {
            "format": "PNG", "width": 10, "height": 10, "bytes": 100,
            "blocks": [{"kind": "ICC profile", "action": "keep"}],
        }
        row = {"status": "inspected", "before": image}
        self.assertEqual(inspection_overview(row)["tone"], "clear")
        self.assertEqual(inspection_overview(row)["pending"], 0)
        row["clean_blockers"] = ["不能确认方向"]
        blocked = inspection_overview(row)
        self.assertEqual(blocked["tone"], "attention")
        self.assertIn("不能确认方向", blocked["notices"])
        failed = inspection_overview({"status": "error", "before": None, "error": "文件不完整"})
        self.assertEqual(failed["tone"], "error")
        self.assertIsNone(failed["pending"])
        self.assertEqual(failed["notices"], ["文件不完整"])
