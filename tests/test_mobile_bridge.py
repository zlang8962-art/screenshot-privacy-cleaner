from pathlib import Path
from tempfile import TemporaryDirectory
import importlib.util
import json
import unittest

from test_cleaner import decoded, jpeg_fixture, png_fixture, segment, SECRET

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
