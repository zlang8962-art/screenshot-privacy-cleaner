from pathlib import Path
from tempfile import TemporaryDirectory
import importlib.util
import json
import unittest

from test_cleaner import (
    decoded, jpeg_fixture, jpeg_with_xmp, png_fixture, png_with_xmp, segment, SECRET, xmp_packet,
)

bridge_path = (
    Path(__file__).resolve().parents[1] / "android/app/src/main/python/mobile_bridge.py"
)
spec = importlib.util.spec_from_file_location("mobile_bridge", bridge_path)
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class MobileBridgeTests(unittest.TestCase):
    def test_jpeg_and_png_leave_verified_candidates(self):
        for original in (jpeg_fixture(), png_fixture()):
            with self.subTest(header=original[:4]), TemporaryDirectory() as temp:
                source, candidate = (Path(temp) / name for name in ("in", "candidate"))
                source.write_bytes(original)
                inspection = json.loads(bridge.inspect(str(source), "", False, False))
                self.assertEqual(inspection["status"], "inspected")
                self.assertFalse(candidate.exists())
                outcome = json.loads(bridge.inspect(str(source), str(candidate), True, False))
                self.assertEqual(outcome["status"], "cleaned", outcome)
                self.assertEqual(inspection["before"], outcome["before"])
                self.assertTrue(outcome["verification"]["removable_blocks_absent"])
                self.assertTrue(outcome["verification"]["coded_image_identical"])
                self.assertFalse(outcome["verification"]["decoded_pixels_identical"])
                cleaned = candidate.read_bytes()
                self.assertNotIn(SECRET, cleaned)
                self.assertEqual(decoded(original), decoded(cleaned))
                self.assertEqual(source.read_bytes(), original)

    def test_mpf_and_broken_image_leave_no_candidate(self):
        jpeg = jpeg_fixture()
        for data in (b"broken", jpeg[:2] + segment(0xE2, b"MPF\0test") + jpeg[2:]):
            with self.subTest(header=data[:4]), TemporaryDirectory() as temp:
                source, candidate = (Path(temp) / name for name in ("in", "candidate"))
                source.write_bytes(data)
                outcome = json.loads(bridge.inspect(str(source), str(candidate), True, False))
                self.assertEqual(outcome["status"], "error", outcome)
                self.assertFalse(candidate.exists())

    def test_xmp_rotation_never_creates_candidate(self):
        for data in (jpeg_with_xmp(6), png_with_xmp(xmp_packet(2, element=True))):
            with self.subTest(header=data[:4]), TemporaryDirectory() as temp:
                source, candidate = (Path(temp) / name for name in ("in", "candidate"))
                source.write_bytes(data)
                inspection = json.loads(bridge.inspect(str(source), "", False, False))
                self.assertIn("旋转或翻转", " ".join(inspection["clean_blockers"]))
                outcome = json.loads(bridge.inspect(str(source), str(candidate), True, False))
                self.assertEqual(outcome["status"], "error")
                self.assertEqual(outcome["clean_blockers"], inspection["clean_blockers"])
                self.assertFalse(candidate.exists())

    def test_same_mobile_detection_lists_values_and_checks_saved_candidate(self):
        for data, name in ((jpeg_fixture(), "JPEG 注释"), (png_fixture(), "PNG Description")):
            with self.subTest(name=name), TemporaryDirectory() as temp:
                source, candidate = (Path(temp) / name for name in ("original", "copy"))
                source.write_bytes(data)
                before = json.loads(bridge.inspect(str(source), "", False, False, True))
                fields = {item["name"]: item["value"] for item in before["local_values"]["before"]}
                self.assertEqual(fields[name], SECRET.decode("ascii"))
                self.assertGreater(before["before"]["metadata_summary"]["to_remove_or_normalize"], 0)
                self.assertFalse(candidate.exists())
                cleaned = json.loads(bridge.inspect(str(source), str(candidate), True, False, True))
                self.assertEqual(cleaned["status"], "cleaned")
                after = json.loads(bridge.inspect(str(candidate), "", False, False, True))
                self.assertEqual(after["before"], cleaned["after"])
                self.assertEqual(after["before"]["metadata_summary"]["to_remove_or_normalize"], 0)
                self.assertEqual(after["local_values"]["before"], [])
                self.assertEqual(source.read_bytes(), data)
