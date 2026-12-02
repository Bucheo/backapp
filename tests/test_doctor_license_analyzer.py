"""모든 이미지는 코드로 만든 합성 이미지이며 실제 면허증을 사용하지 않습니다."""
import io
import random
import unittest
from unittest.mock import patch

from PIL import ExifTags, Image, ImageDraw, ImageOps, PngImagePlugin

from app.service import doctor_license_analyzer as analyzer
from app.service.doctor_license_storage import MAX_IMAGE_BYTES

PATCH = (320, 256, 192, 96)


def document(seed=0, size=(960, 640)):
    rng = random.Random(seed)
    image = Image.new("RGB", size, (244, 241, 232))
    draw = ImageDraw.Draw(image)
    for y in range(40, size[1] - 40, 36):
        x = 40
        while x < size[0] - 80:
            word = "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ0123456789") for _ in range(rng.randint(3, 8)))
            draw.text((x, y), word, fill=(30, 30, 40), font_size=20)
            x += len(word) * 15 + 24
    draw.ellipse((700, 440, 860, 600), outline=(190, 30, 30), width=8)
    return image


def encode(image, format="JPEG", **options):
    output = io.BytesIO()
    image.save(output, format, **options)
    return output.getvalue()


def spliced(**options):
    """품질 80으로 저장된 문서에 압축된 적 없는 조각을 붙인 뒤 품질 95로 저장합니다."""
    base = Image.open(io.BytesIO(encode(document(), quality=80))).convert("RGB")
    x, y, w, h = PATCH
    base.paste(Image.frombytes("L", (w, h), random.Random(1).randbytes(w * h)), (x, y))
    return encode(base, quality=95, **options)


def overlaps(box, target):
    x, y, w, h = box
    tx, ty, tw, th = target
    return x < tx + tw and tx < x + w and y < ty + th and ty < y + h


def codes(result):
    return [reason.code for reason in result.reasons]


def exif_with(software=None, modified=None, captured=None, orientation=None):
    exif = Image.Exif()
    if software:
        exif[ExifTags.Base.Software] = software
    if modified:
        exif[ExifTags.Base.DateTime] = modified
    if orientation:
        exif[ExifTags.Base.Orientation] = orientation
    if captured:
        exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = captured
    return exif


def xmp(body):
    return ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description '
        'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" ' + body + "</x:xmpmeta>").encode()


class MetadataTests(unittest.TestCase):
    def analyze(self, **options):
        return analyzer.analyze_license(encode(document(), quality=95, **options))

    def test_missing_metadata_is_not_a_signal(self):
        for format in ["JPEG", "PNG", "WEBP"]:
            result = analyzer.analyze_license(encode(document(), format))
            self.assertEqual((result.level, result.reasons), ("NO_SIGNAL", []), format)

    def test_editor_in_exif_is_reported_without_copying_file_text(self):
        result = self.analyze(exif=exif_with(software="Adobe Photoshop 25.0 <private-owner>"))
        self.assertEqual((result.level, codes(result)), ("REVIEW", ["EDITING_SOFTWARE"]))
        self.assertIn("Adobe Photoshop", result.reasons[0].message)
        self.assertNotIn("private-owner", result.model_dump_json())

    def test_camera_firmware_and_similar_words_are_not_editors(self):
        for software in ["17.1.2", "G991NKSU5CVHF", "Canvas Scanner", "ScanGimpo"]:
            self.assertEqual(codes(self.analyze(exif=exif_with(software=software))), [], software)

    def test_xmp_creator_tool_is_read_but_namespace_is_ignored(self):
        self.assertEqual(codes(self.analyze(xmp=xmp('photoshop:DateCreated="2026-01-01"/>'))), [])
        for body in ['xmp:CreatorTool="GIMP 2.10"/>', "><xmp:CreatorTool>GIMP 2.10</xmp:CreatorTool></rdf:Description>"]:
            self.assertEqual(codes(self.analyze(xmp=xmp(body))), ["EDITING_SOFTWARE"], body)

    def test_png_text_records_editor_and_generator(self):
        for chunks, expected in [({"Software": "Paint.NET 5.0"}, "EDITING_SOFTWARE"),
                ({"parameters": "a card\nSteps: 20, Sampler: Euler"}, "GENERATIVE_AI"),
                ({"prompt": "{}", "workflow": "{}"}, "GENERATIVE_AI")]:
            info = PngImagePlugin.PngInfo()
            for key, value in chunks.items():
                info.add_text(key, value)
            result = analyzer.analyze_license(encode(document(), "PNG", pnginfo=info))
            self.assertEqual(codes(result), [expected], chunks)

    def test_ai_digital_source_type_is_reported(self):
        body = 'Iptc4xmpExt:DigitalSourceType="http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"/>'
        self.assertEqual(codes(self.analyze(xmp=xmp(body))), ["GENERATIVE_AI"])

    def test_only_later_modification_beyond_tolerance_is_reported(self):
        captured = "2026:01:01 10:00:00"
        for modified, expected in [(captured, []), ("2026:01:01 10:00:50", []), ("2025:12:31 10:00:00", []),
                ("invalid", []), ("2026:01:02 10:00:00", ["MODIFIED_AFTER_CAPTURE"])]:
            result = self.analyze(exif=exif_with(modified=modified, captured=captured))
            self.assertEqual(codes(result), expected, modified)


class ErrorLevelTests(unittest.TestCase):
    def test_untouched_documents_have_no_region(self):
        for seed in range(5):
            for quality in [75, 85, 95]:
                result = analyzer.analyze_license(encode(document(seed), quality=quality))
                self.assertEqual(result.stages["ela"], "DONE")
                self.assertEqual(result.reasons, [], (seed, quality))

    def test_spliced_region_is_located(self):
        result = analyzer.analyze_license(spliced())
        self.assertEqual(result.level, "REVIEW")
        self.assertEqual(set(codes(result)), {"ELA_REGION"})
        for reason in result.reasons:
            self.assertTrue(overlaps(reason.box, PATCH), reason.box)

    def test_box_follows_exif_orientation(self):
        upright = analyzer.analyze_license(spliced()).reasons[0].box
        size = (960, 640)
        for orientation in range(1, 9):
            raw = spliced(exif=exif_with(orientation=orientation))
            box = analyzer.analyze_license(raw).reasons[0].box
            # 같은 위치에 표시한 마스크를 normalize_license와 같은 방식으로 회전한 결과와 비교합니다.
            mask = Image.new("L", size)
            x, y, w, h = upright
            mask.paste(255, (x, y, x + w, y + h))
            mask.getexif()[ExifTags.Base.Orientation] = orientation
            left, top, right, bottom = ImageOps.exif_transpose(mask).getbbox()
            self.assertEqual(box, (left, top, right - left, bottom - top), orientation)

    def test_non_jpeg_and_featureless_images_are_skipped(self):
        for raw in [encode(document(), "PNG"), encode(document(), "WEBP"),
                encode(Image.new("RGB", (640, 480), "white")), encode(Image.new("RGB", (8, 8), "white"))]:
            result = analyzer.analyze_license(raw)
            self.assertEqual(result.stages["ela"], "SKIPPED")
            self.assertEqual(result.level, "NO_SIGNAL")


class FailureTests(unittest.TestCase):
    def assert_unavailable(self, raw):
        result = analyzer.analyze_license(raw)
        self.assertEqual(result.level, "UNAVAILABLE")
        self.assertEqual(result.stages, {"metadata": "FAILED", "ela": "FAILED"})
        self.assertEqual(result.reasons, [])

    def test_invalid_inputs_do_not_raise(self):
        for raw in [b"", b"not an image", b"x" * (MAX_IMAGE_BYTES + 1), encode(document(), quality=95)[:200],
                encode(document(), "GIF")]:
            self.assert_unavailable(raw)

    def test_too_many_pixels_are_not_decoded(self):
        with patch.object(analyzer, "MAX_IMAGE_PIXELS", 100):
            self.assert_unavailable(encode(document(), quality=95))

    def test_one_failed_stage_keeps_other_results(self):
        raw = encode(document(), quality=95, exif=exif_with(software="GIMP 2.10"))
        with patch.object(analyzer, "error_level_regions", side_effect=RuntimeError("boom")):
            result = analyzer.analyze_license(raw)
            clean = analyzer.analyze_license(encode(document(), quality=95))
        self.assertEqual((result.level, codes(result)), ("REVIEW", ["EDITING_SOFTWARE"]))
        self.assertEqual(result.stages, {"metadata": "DONE", "ela": "FAILED"})
        # 일부라도 확인하지 못했으면 특이 신호 없음으로 표시하지 않습니다.
        self.assertEqual(clean.level, "UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
