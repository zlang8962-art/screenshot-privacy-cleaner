from concurrent.futures import ThreadPoolExecutor
from hashlib import md5, sha256
from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

from PIL import Image, ImageCms, ImageOps, PngImagePlugin

from screenshot_cleaner.containers import PNG_MAGIC, EXTENDED_XMP, XMP, parse, ImageError
from screenshot_cleaner.service import batch_report, inputs, process, save_report

SECRET = b"SYNTHETIC-PRIVATE-MARKER"


def synthetic_profile():
    profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    # Use a fixed creation time so generated PNG chunks and example reports are reproducible.
    profile[24:36] = struct.pack(">6H", 2000, 1, 1, 0, 0, 0)
    return bytes(profile)


PROFILE = synthetic_profile()


def encode(image, format_name, **options):
    output = BytesIO()
    with image:
        image.save(output, format=format_name, **options)
    return output.getvalue()


def exif(orientation=1):
    tags = Image.Exif()
    tags[0x010F] = "vivo synthetic"
    tags[0x0110] = SECRET.decode("ascii")
    tags[0x0112] = orientation
    tags[0x0132] = "2000:01:01 01:00:00"
    tags[0x8825] = {1: "N", 2: (0, 1, 0)}
    tags[0x8769] = {0x9003: "2000:02:03 04:05:06", 0x927C: SECRET, 0xA431: "synthetic serial"}
    return tags


def segment(marker, data):
    return bytes((0xFF, marker)) + struct.pack(">H", len(data) + 2) + data


def chunk(name, payload=b""):
    body = name + payload
    return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body))


def xmp_packet(orientation=None, *, element=False):
    attribute = f' tiff:Orientation="{orientation}"' if orientation is not None and not element else ""
    contents = f"<tiff:Orientation>{orientation}</tiff:Orientation>" if element else ""
    return (
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
        ' xmlns:tiff="http://ns.adobe.com/tiff/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<rdf:Description rdf:about=""{attribute}>'
        f"{contents}<dc:description>{SECRET.decode('ascii')}</dc:description>"
        "</rdf:Description></rdf:RDF>"
    ).encode("ascii")


def extended_segment(packet, offset=0, end=None):
    guid = md5(packet, usedforsecurity=False).hexdigest().upper().encode("ascii")
    return segment(0xE1, EXTENDED_XMP + guid + struct.pack(">II", len(packet), offset)
                   + packet[offset:end])


def jpeg_with_xmp(orientation):
    jpeg = encode(Image.new("RGB", (31, 19)), "JPEG")
    return jpeg[:2] + segment(0xE1, XMP + xmp_packet(orientation)) + jpeg[2:]


def png_with_xmp(packet, *, compressed=True):
    info = PngImagePlugin.PngInfo()
    info.add_itxt("XML:com.adobe.xmp", packet.decode("utf-8"), zip=compressed)
    return encode(Image.new("RGB", (31, 19)), "PNG", pnginfo=info)


def jpeg_fixture(**options):
    image = Image.new("RGB", (48, 40))
    image.putdata([((i * 7) % 256, (i * 11) % 256, (i * 19) % 256) for i in range(1920)])
    jpeg = encode(image, "JPEG", exif=exif(), **options)
    iptc = b"\x1c\x02\x50\x00\x05Alice"
    irb = b"8BIM\x04\x04\x00\x00" + struct.pack(">I", len(iptc)) + iptc
    extras = [
        segment(0xE1, XMP + xmp_packet()),
        extended_segment(xmp_packet()),
        segment(0xED, b"Photoshop 3.0\0" + irb),
        segment(0xEB, b"vivo: \xff\xd9 " + SECRET),
        segment(0xFE, SECRET),
    ]
    return jpeg[:2] + b"".join(extras) + jpeg[2:] + b"OriginOS " + SECRET


def png_fixture():
    info = PngImagePlugin.PngInfo()
    info.add_text("Description", SECRET.decode("ascii"))
    info.add_text("Author", SECRET.decode("ascii"), zip=True)
    info.add_itxt("XML:com.adobe.xmp", xmp_packet().decode("ascii"), zip=True)
    info.add_text("Raw profile type iptc", SECRET.decode("ascii"))
    info.add(b"vpAg", b"vivo " + SECRET)
    image = Image.new("P", (19, 15))
    image.putdata([i % 3 for i in range(285)])
    image.putpalette([128, 0, 0, 0, 128, 0, 10, 0, 255])
    png = encode(image, "PNG", pnginfo=info, transparency=b"\x00\x80\xff",
                 exif=exif(), icc_profile=PROFILE, dpi=(120, 120))
    return png[:-12] + chunk(b"vvAg", b"Funtouch OS " + SECRET) + png[-12:] + SECRET


def decoded(data):
    with Image.open(BytesIO(data)) as image:
        image.load()
        return image.size, image.mode, image.tobytes(), image.convert("RGBA").tobytes()


class CleanerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)

    def write(self, name, data):
        source = self.base / name
        source.write_bytes(data)
        return source

    def test_jpeg_xmp_orientation_detected_before_save(self):
        for orientation in range(2, 9):
            with self.subTest(orientation=orientation):
                source = self.write("private_20260102.jpg", jpeg_with_xmp(orientation))
                inspection = process(source)
                self.assertEqual(inspection["status"], "inspected")
                self.assertIn("旋转或翻转", " ".join(inspection["clean_blockers"]))
                self.assertIsNone(process(source, clean=True)["output"])
        self.assertFalse((self.base / "cleaned").exists())

    def test_png_xmp_orientation_in_text_encodings(self):
        packet = xmp_packet(8, element=True)
        png = encode(Image.new("RGB", (31, 19)), "PNG")
        profile = b"xmp\n" + str(len(packet)).encode("ascii") + b"\n" + packet.hex().encode("ascii")
        for index, image in enumerate((
            png_with_xmp(packet, compressed=False),
            png_with_xmp(packet),
            png[:33] + chunk(b"tEXt", b"XML:com.adobe.xmp\x00" + packet) + png[33:],
            png[:33] + chunk(b"zTXt", b"XML:com.adobe.xmp\x00\x00" + zlib.compress(packet)) + png[33:],
            png[:33] + chunk(b"tEXt", b"Raw profile type xmp\x00" + profile) + png[33:],
        )):
            with self.subTest(encoding=index):
                source = self.write(f"orient-{index}.png", image)
                result = process(source, clean=True)
                self.assertIn("旋转或翻转", result["error"])
                self.assertIsNone(result["output"])

    def test_jpeg_reassembles_extended_xmp_before_checking_direction(self):
        packet = xmp_packet(6, element=True)
        split = packet.index(b"Orientation") + 4
        jpeg = encode(Image.new("RGB", (31, 19)), "JPEG")
        second = extended_segment(packet, split)
        first = extended_segment(packet, 0, split)
        for extra, issue in ((second + first, "旋转或翻转"), (second, "无法可靠确认")):
            source = self.write("extended.jpg", jpeg[:2] + extra + jpeg[2:])
            result = process(source, clean=True)
            self.assertIn(issue, result["error"])
            self.assertIsNone(result["output"])

    def test_xmp_normal_direction_is_removed_and_bad_xml_is_blocked(self):
        for name, original in (("normal.jpg", jpeg_with_xmp(1)),
                               ("normal.png", png_with_xmp(xmp_packet(1, element=True)))):
            source = self.write(name, original)
            cleaned = self.assertVerified(source, process(source, clean=True))
            self.assertNotIn(b"Orientation", cleaned)
        for packet in (b"<broken>", xmp_packet(9), b"x" * (1024 * 1024 + 1)):
            source = self.write("invalid.png", png_with_xmp(packet))
            result = process(source, clean=True)
            self.assertIn("无法可靠确认", result["error"])
            self.assertIsNone(result["output"])

    def assertVerified(self, source, result, expected="cleaned", directory=None):
        self.assertEqual(result["status"], expected, result)
        self.assertTrue(all(result["verification"].values()), result)
        output = (directory or (source.parent / "cleaned")) / result["output"]
        original_bytes = source.read_bytes()
        cleaned_bytes = output.read_bytes()
        self.assertEqual(decoded(original_bytes), decoded(cleaned_bytes))
        self.assertEqual(parse(original_bytes).image_digest, parse(cleaned_bytes).image_digest)
        self.assertNotIn(SECRET, cleaned_bytes)
        self.assertFalse(parse(cleaned_bytes).edits)
        return cleaned_bytes

    def test_jpeg_exif_iptc_xmp_vendor_and_trailer(self):
        original = jpeg_fixture()
        source = self.write("截图.jpg", original)
        report = process(source, clean=True)
        cleaned = self.assertVerified(source, report)
        self.assertEqual(source.read_bytes(), original)
        kinds = {entry["kind"] for entry in report["before"]["blocks"]}
        self.assertTrue({"EXIF", "XMP", "Extended XMP", "Photoshop/IPTC", "Comment",
                         "Unknown application segment", "Trailer"} <= kinds)
        self.assertEqual(sum(entry["vivo_text_hint"] for entry in report["before"]["blocks"]), 3)
        self.assertTrue({"GPSInfo", "Model", "DateTimeOriginal", "MakerNote", "BodySerialNumber"}
                        <= set(report["before"]["exif_fields_detected"]))
        self.assertEqual(report["after"]["exif_fields_detected"], [])
        with Image.open(BytesIO(cleaned)) as image:
            self.assertFalse(image.getexif())
            self.assertNotIn("xmp", image.info)
            self.assertFalse(getattr(image, "photoshop", {}))
        self.assertNotIn(SECRET.decode("ascii"), json.dumps(report))

    def test_progressive_jpeg_with_restart_and_between_scan_metadata(self):
        original = jpeg_fixture(progressive=True, restart_marker_blocks=1)
        self.assertTrue(any(bytes((0xFF, number)) in original for number in range(0xD0, 0xD8)))
        first_scan = original.index(b"\xff\xda")
        next_scan = original.index(b"\xff\xda", first_scan + 2)
        original = original[:next_scan] + segment(0xE9, SECRET) + original[next_scan:]
        source = self.write("progressive.jpg", original)
        self.assertVerified(source, process(source, clean=True))

    def test_zero_orientation_and_vivo_screenshot_trailer(self):
        image = Image.new("RGB", (19, 7), "green")
        image.putpixel((0, 0), (255, 10, 30))
        jpeg = encode(image, "JPEG", exif=exif(orientation=0))
        namespace = "com.vivo.smartshot.screenshot."
        fields = {namespace + "scene": SECRET.decode("ascii"), namespace + "mode": "synthetic", "version": 1}
        tail = b"vivo" + json.dumps(fields).encode("utf-8") + b"\0synthetic-footer"
        source = self.write("synthetic-vivo.jpg", jpeg + tail)
        result = process(source, clean=True)
        cleaned = self.assertVerified(source, result)
        self.assertEqual(result["clean_blockers"], [])
        self.assertTrue(any("0" in note for note in result["notes"]))
        trailer = next(block for block in result["before"]["blocks"] if block["marker"] == "EOI+")
        self.assertEqual(trailer["kind"], "vivo screenshot trailer")
        self.assertEqual(set(trailer["fields"]), set(fields))
        self.assertNotIn(SECRET.decode("ascii"), json.dumps(result))
        inspected = process(source, local_details=True)
        values = {item["name"]: item["value"] for item in inspected["local_values"]["before"]}
        self.assertEqual(values[namespace + "scene"], fields[namespace + "scene"])
        self.assertEqual(cleaned[-2:], b"\xff\xd9")
        self.assertFalse(result["after"]["exif_fields_detected"])
        with Image.open(BytesIO(jpeg)) as before, Image.open(BytesIO(cleaned)) as after:
            self.assertEqual(ImageOps.exif_transpose(before).tobytes(),
                             ImageOps.exif_transpose(after).tobytes())

    def test_other_vivo_trailers_remain_generic(self):
        jpeg = encode(Image.new("RGB", (9, 7)), "JPEG")
        for tail in (b'vivo{"version":1}\0', b'vivo{"broken"\0', b'vivo{"version":1}'):
            with self.subTest(tail=tail):
                block = parse(jpeg + tail).blocks[-1]
                self.assertEqual(block.kind, "Trailer")
                self.assertEqual(block.action, "remove")
                self.assertTrue(block.vivo_text_hint)

    def test_png_text_palette_alpha_unknown_chunks_and_trailer(self):
        original = png_fixture()
        source = self.write("透明截图.png", original)
        result = process(source, clean=True)
        cleaned = self.assertVerified(source, result)
        self.assertEqual(source.read_bytes(), original)
        before = result["before"]["blocks"]
        self.assertTrue({"EXIF", "XMP", "IPTC text profile", "Text", "Trailer",
                         "Unknown ancillary chunk", "ICC profile"} <= {block["kind"] for block in before})
        self.assertEqual([entry["kind"] for entry in result["after"]["blocks"]], ["ICC profile"])
        self.assertEqual(sum(entry["vivo_text_hint"] for entry in before), 3)
        with Image.open(BytesIO(cleaned)) as image:
            image.load()
            self.assertEqual(image.text, {})
            self.assertFalse(image.getexif())
            self.assertEqual(image.info["icc_profile"], PROFILE)

    def test_strip_icc_is_opt_in(self):
        for name, original in (("icc.png", png_fixture()), ("icc.jpg", jpeg_fixture(icc_profile=PROFILE))):
            with self.subTest(name=name):
                source = self.write(name, original)
                result = process(source, clean=True, strip_icc=True)
                cleaned = self.assertVerified(source, result)
                self.assertFalse(any(b["kind"] == "ICC profile" for b in result["after"]["blocks"]))
                with Image.open(BytesIO(cleaned)) as image:
                    self.assertNotIn("icc_profile", image.info)

    def test_jfif_thumbnail_and_density_normalized(self):
        original = encode(Image.new("RGB", (5, 5)), "JPEG")
        thumb = b"JFIF\0\x01\x01\x01\x00\x78\x00\x78\x01\x01\x10\x20\x30"
        source = self.write("thumbnail.jpg", original[:2] + segment(0xE0, thumb) + original[20:])
        result = process(source, clean=True)
        cleaned = self.assertVerified(source, result)
        self.assertEqual(result["before"]["blocks"][0]["action"], "normalize")
        self.assertEqual(cleaned, original)

    def test_cmyk_keeps_adobe_transform(self):
        original = encode(Image.new("CMYK", (9, 7), (4, 90, 51, 60)), "JPEG")
        source = self.write("cmyk.jpg", original[:2] + segment(0xE9, SECRET) + original[2:])
        result = process(source, clean=True)
        self.assertEqual(self.assertVerified(source, result), original)
        self.assertEqual(result["after"]["blocks"][0]["kind"], "Adobe color transform")

    def test_png_sixteen_bit_and_split_idat(self):
        header = chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 16, 0, 0, 0, 0))
        scanlines = b"\0\x00\x44\xab\xcd\0\xef\x01\x12\x33"
        packed = zlib.compress(scanlines)
        raw = PNG_MAGIC + header + chunk(b"IDAT", packed[:3]) + chunk(b"IDAT", packed[3:]) + chunk(b"IEND")
        source = self.write("16bit.png", raw + SECRET)
        cleaned = self.assertVerified(source, process(source, clean=True))
        self.assertEqual(cleaned, raw)
        with Image.open(BytesIO(cleaned)) as image:
            self.assertEqual(list(image.getdata()), [0x44, 0xABCD, 0xEF01, 0x1233])

    def test_long_png_with_high_compression_ratio(self):
        info = PngImagePlugin.PngInfo()
        info.add_text("Description", SECRET.decode("ascii"))
        data = encode(Image.new("RGBA", (1080, 4600), (12, 80, 130, 150)), "PNG", pnginfo=info)
        self.assertLess(len(data), 65_536)
        source = self.write("long.png", data)
        self.assertVerified(source, process(source, clean=True))

    def test_adam7_small_interlaced_png(self):
        header = chunk(b"IHDR", struct.pack(">IIBBBBB", 3, 3, 8, 0, 0, 0, 1))
        # The seven passes for this geometry contain respectively 1, 0, 0, 1, 2, 2 and 3 pixels.
        raw = b"\0\x00\0\x02\0\x06\x08\0\x01\0\x07\0\x03\x04\x05"
        image = PNG_MAGIC + header + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND")
        source = self.write("adam7.png", image + SECRET)
        cleaned = self.assertVerified(source, process(source, clean=True))
        with Image.open(BytesIO(cleaned)) as decoded_image:
            self.assertEqual(list(decoded_image.getdata()), list(range(9)))

    def test_orientation_mpf_and_apng_are_inspectable_but_refused(self):
        oriented = encode(Image.new("RGB", (9, 6)), "JPEG", exif=exif(orientation=6))
        ordinary = encode(Image.new("RGB", (9, 6)), "JPEG")
        mpf = ordinary[:2] + segment(0xE2, b"MPF\0synthetic") + ordinary[2:]
        with Image.new("RGB", (9, 6), "red") as frame:
            apng = encode(Image.new("RGB", (9, 6), "green"), "PNG", save_all=True,
                          append_images=[frame], duration=30)
        for filename, data, term in (("rotate.jpg", oriented, "方向"), ("extra.jpg", mpf, "MPF"),
                                     ("animation.png", apng, "APNG")):
            with self.subTest(filename=filename):
                source = self.write(filename, data)
                inspection = process(source)
                self.assertEqual(inspection["status"], "inspected")
                self.assertIn(term, " ".join(inspection["clean_blockers"]))
                cleaned = process(source, clean=True)
                self.assertEqual(cleaned["status"], "error")
                self.assertIsNone(cleaned["output"])
        self.assertFalse((self.base / "cleaned").exists())

    def test_bad_files_never_get_an_output(self):
        jpeg = encode(Image.new("RGB", (9, 6)), "JPEG")
        png = encode(Image.new("RGB", (9, 6)), "PNG")
        compressed_tail = (PNG_MAGIC + png[8:33]
                           + chunk(b"IDAT", zlib.compress(bytes(168)) + SECRET) + chunk(b"IEND"))
        corrupt = (
            b"", b"not an image", jpeg[:-1], jpeg[:2] + b"\xff\xe9\xff\xff" + jpeg[2:],
            png[:-4], png[:29] + bytes((png[29] ^ 1,)) + png[30:],
            png[:33] + chunk(b"VpAg", SECRET) + png[33:],
            compressed_tail,
            PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", 32_000_001, 1, 8, 2, 0, 0, 0)),
        )
        for index, data in enumerate(corrupt):
            with self.subTest(index=index):
                source = self.write(f"bad-{index}.jpg", data)
                outcome = process(source, clean=True)
                self.assertEqual(outcome["status"], "error")
                self.assertEqual(source.read_bytes(), data)
        self.assertFalse((self.base / "cleaned").exists())

    def test_prefix_truncations_have_no_unhandled_parser_exceptions(self):
        for original in (jpeg_fixture(), png_fixture()):
            trailer_start = next(b.offset for b in parse(original).blocks if b.kind == "Trailer")
            for length in range(trailer_start):
                with self.assertRaises(ImageError, msg=f"length={length}"):
                    parse(original[:length])

    def test_size_limit_and_decoder_failure(self):
        source = self.write("input.jpg", jpeg_fixture())
        with patch("screenshot_cleaner.service.MAX_BYTES", 100), patch(
                "screenshot_cleaner.containers.MAX_BYTES", 100):
            self.assertIn("64 MiB", process(source, clean=True)["error"])
        with patch("screenshot_cleaner.service.pixel_digest", side_effect=[("RGB", b"a"), ("RGB", b"b")]):
            failed = process(source, clean=True)
        self.assertFalse(failed["verification"]["decoded_pixels_identical"])
        self.assertIsNone(failed["output"])
        self.assertFalse((self.base / "cleaned").exists())

    def test_concurrent_copies_and_no_original_overwrite(self):
        original = jpeg_fixture()
        source = self.write("same.jpg", original)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: process(source, clean=True, output_dir=self.base), range(3)))
        self.assertEqual(len({r["output"] for r in results}), 3)
        for result in results:
            self.assertRegex(result["output"], r"^image-[0-9a-f]{16}\.jpg$")
            self.assertVerified(source, result, directory=self.base)
        self.assertEqual(sha256(source.read_bytes()).digest(), sha256(original).digest())
        self.assertFalse(list(self.base.glob("*.tmp")))

    def test_already_clean_copy_and_collision_safe_reports(self):
        source = self.write("clean.png", encode(Image.new("RGBA", (8, 6)), "PNG"))
        existing = self.write("image-0000000000000000.png", b"existing")
        with patch("screenshot_cleaner.service.token_hex", side_effect=["0" * 16, "1" * 16]):
            result = process(source, clean=True, output_dir=self.base)
        self.assertEqual(result["output"], "image-1111111111111111.png")
        self.assertEqual(existing.read_bytes(), b"existing")
        self.assertEqual(self.assertVerified(source, result, expected="copied", directory=self.base),
                         source.read_bytes())
        report = batch_report([result], clean=True, strip_icc=False)
        self.assertEqual(report["schema_version"], 2)
        self.assertEqual(report["files"][0]["input"], "image-001")
        self.assertEqual(result["input"], source.name)
        path = self.base / "前后报告.json"
        save_report(path, report)
        saved = path.read_bytes()
        with self.assertRaises(FileExistsError):
            save_report(path, {"different": True})
        self.assertEqual(path.read_bytes(), saved)

    def test_cli_mixed_batch_report_and_readonly_inspection(self):
        good = self.write("中文.jpg", jpeg_fixture())
        self.write("broken.png", b"truncated")
        (self.base / "nested").mkdir()
        (self.base / "nested" / "unselected.png").write_bytes(png_fixture())
        project = Path(__file__).resolve().parents[1]
        cmd = [sys.executable, "-m", "screenshot_cleaner"]
        scanned = subprocess.run(cmd + ["inspect", str(good)], cwd=project, capture_output=True)
        self.assertEqual(scanned.returncode, 0, scanned.stderr)
        self.assertEqual(json.loads(scanned.stdout)["files"][0]["status"], "inspected")
        self.assertFalse((self.base / "cleaned").exists())
        chosen = list(inputs([self.base, good]))
        self.assertEqual({p.name for p in chosen}, {"中文.jpg", "broken.png"})
        self.assertEqual(len(chosen), 2)
        report = self.base / "batch.json"
        run = subprocess.run(cmd + ["clean", str(self.base), "--report", str(report)],
                             cwd=project, capture_output=True)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout, report.read_bytes())
        outcome = {entry["input"]: entry["status"] for entry in json.loads(run.stdout)["files"]}
        self.assertEqual(outcome, {"image-001": "error", "image-002": "cleaned"})
        self.assertNotIn("broken.png", run.stdout.decode("utf-8"))
        self.assertNotIn(good.name, run.stdout.decode("utf-8"))

    def test_same_detection_checks_original_and_saved_copy(self):
        for name, data, value_name in (("sample.jpg", jpeg_fixture(), "JPEG 注释"),
                                       ("sample.png", png_fixture(), "PNG Description")):
            with self.subTest(name=name):
                source = self.write(name, data)
                before = process(source, local_details=True)
                fields = {item["name"]: item["value"] for item in before["local_values"]["before"]}
                self.assertEqual(fields[value_name], SECRET.decode("ascii"))
                self.assertEqual(fields["EXIF Model"], SECRET.decode("ascii"))
                if name.endswith(".png"):
                    self.assertEqual(fields["PNG Author"], SECRET.decode("ascii"))
                self.assertGreater(before["before"]["metadata_summary"]["to_remove_or_normalize"], 0)
                self.assertIsNone(before["output"])

                clean = process(source, clean=True, local_details=True)
                copy = self.base / "cleaned" / clean["output"]
                after = process(copy, local_details=True)
                self.assertIsNone(after["output"])
                self.assertEqual(after["before"], clean["after"])
                self.assertEqual(after["before"]["metadata_summary"]["to_remove_or_normalize"], 0)
                self.assertGreater(after["before"]["metadata_summary"]["retained"], 0)
                self.assertEqual(after["local_values"]["before"], [])
                self.assertEqual(source.read_bytes(), data)
                public = json.dumps(batch_report([before, clean, after], clean=True, strip_icc=False))
                self.assertNotIn(SECRET.decode("ascii"), public)
                self.assertNotIn("local_values", public)
                self.assertNotIn(name, public)


if __name__ == "__main__":
    unittest.main()
