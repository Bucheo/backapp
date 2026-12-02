"""가중치를 내려받지 않습니다. 모델이 필요한 검사는 작은 무작위 ViT를 만들어 실행합니다."""
import importlib.util
import random
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops

from app.config.license_model import IMAGE_SIZE, LICENSE_LABELS

HAS_TORCH = bool(importlib.util.find_spec("torch") and importlib.util.find_spec("torchvision"))
HAS_TRANSFORMERS = HAS_TORCH and bool(importlib.util.find_spec("transformers"))
HAS_OPENCV = bool(importlib.util.find_spec("cv2") and importlib.util.find_spec("numpy"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import generate_license_dataset as dataset


def perspective_coefficients(corners, size):
    """출력 좌표의 네 꼭짓점이 원본의 네 모서리에 대응하도록 하는 PIL 원근 변환 계수."""
    import numpy as np

    width, height = size
    rows, values = [], []
    for (x, y), (u, v) in zip(corners, [(0, 0), (width, 0), (width, height), (0, height)]):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        values += [u, v]
    return np.linalg.solve(np.array(rows, float), np.array(values, float)).tolist()


@unittest.skipUnless(dataset.available_fonts(), "한글 글꼴이 필요합니다.")
class DatasetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_source_documents_never_cross_splits(self):
        split = dataset.split_sources(100, seed=3)
        self.assertEqual([len(split[name]) for name in ("train", "val", "test")], [70, 15, 15])
        self.assertEqual(sorted(sum(split.values(), [])), list(range(100)))

    def test_generated_folders_are_balanced_and_not_mixed(self):
        counts = dataset.generate(self.root / "data", 8, 0, dataset.available_fonts())
        self.assertEqual(sum(counts.values()), 8 * len(LICENSE_LABELS))
        for split in counts:
            names = {label: sorted(p.name for p in (self.root / "data" / split / label).iterdir()) for label in LICENSE_LABELS}
            self.assertEqual(len(set(map(tuple, names.values()))), 1, split)
        with self.assertRaises(SystemExit):
            dataset.generate(self.root / "data", 8, 0, dataset.available_fonts())

    def test_generation_is_reproducible_and_classes_differ(self):
        fonts = dataset.available_fonts()
        first, second = dataset.make_source("1", fonts), dataset.make_source("1", fonts)
        self.assertEqual({k: v.tobytes() for k, v in first.items()}, {k: v.tobytes() for k, v in second.items()})
        self.assertEqual(len({v.tobytes() for v in first.values()}), len(LICENSE_LABELS))


@unittest.skipUnless(HAS_TORCH and dataset.available_fonts(), "torch와 한글 글꼴이 필요합니다.")
class StressConditionTests(unittest.TestCase):
    def test_diverse_profile_and_holdout_conditions_are_reproducible(self):
        import stress_license_vit as stress
        fonts = dataset.available_fonts()
        first, second = (dataset.make_diverse_source("7", fonts) for _ in range(2))
        self.assertEqual({k: v.tobytes() for k, v in first.items()}, {k: v.tobytes() for k, v in second.items()})
        self.assertEqual(len({v.tobytes() for v in first.values()}), len(LICENSE_LABELS))
        rows = stress.holdout_conditions(fonts)
        self.assertEqual(len(rows), len(stress.HOLDOUT) * len(LICENSE_LABELS))
        for name, _, make, capture in rows:
            a, b = (stress.make_image(make, capture, 0, 0, fonts) for _ in range(2))
            self.assertEqual(a.tobytes(), b.tobytes(), name)

    def test_conditions_are_reproducible_and_edits_stay_in_their_region(self):
        import stress_license_vit as stress
        fonts = dataset.available_fonts()
        rows = {name: (make, capture) for name, _, make, capture in stress.conditions(fonts)}
        for name, (make, capture) in rows.items():
            first, second = (stress.make_image(make, capture, 0, 0, fonts) for _ in range(2))
            self.assertEqual(first.tobytes(), second.tobytes(), name)
        # 촬영 효과를 빼고 비교하면 변조는 해당 영역만 바꿔야 합니다.
        keep = lambda image, rng: image
        original = stress.make_image(rows["기준: 정상"][0], keep, 0, 0, fonts)
        for name, region in [("사진 교체: 흔적 모두 제거", dataset.PHOTO),
                ("정보 변조: 배경·글자 모두 일치", (dataset.FIELD_X - 6, 0, dataset.FIELD_X + dataset.FIELD_WIDTH, 640))]:
            edited = stress.make_image(rows[name][0], keep, 0, 0, fonts)
            left, top, right, bottom = ImageChops.difference(original, edited).getbbox()
            self.assertTrue(left >= region[0] and top >= region[1] and right <= region[2] and bottom <= region[3], name)


@unittest.skipUnless(HAS_OPENCV and dataset.available_fonts(), "OpenCV와 한글 글꼴이 필요합니다.")
class DocumentPreprocessTests(unittest.TestCase):
    def setUp(self):
        from app.util import license_image_util
        self.util = license_image_util
        rng = random.Random(1)
        self.document = dataset.render(dataset.person(rng), dataset.portrait(rng, (210, 260)),
            dataset.available_fonts(), rng)

    def test_tilted_document_is_cropped_back_to_its_corners(self):
        photo = Image.new("RGB", (1300, 1000), (40, 90, 60))
        corners = [(190, 150), (1130, 220), (1080, 850), (150, 770)]
        placed = self.document.convert("RGBA").transform(photo.size, Image.Transform.PERSPECTIVE,
            perspective_coefficients(corners, self.document.size), Image.Resampling.BICUBIC)
        photo.paste(placed, (0, 0), placed)
        quad = self.util.find_document(photo)
        self.assertIsNotNone(quad)
        for found, expected in zip(quad.tolist(), corners):
            self.assertLess(max(abs(a - b) for a, b in zip(found, expected)), 12, (found, expected))
        result, found = self.util.rectify_document(photo)
        self.assertTrue(found)
        self.assertEqual(result.size, self.util.DOCUMENT_SIZE)

    def test_missing_document_keeps_the_original(self):
        blank = Image.new("RGB", (640, 480), (120, 120, 120))
        result, found = self.util.rectify_document(blank)
        self.assertFalse(found)
        self.assertEqual(result.tobytes(), blank.tobytes())
        self.assertEqual(self.util.prepare_license_image(blank, True, True).tobytes(), blank.tobytes())

    def test_illumination_correction_removes_cast_but_keeps_local_patch(self):
        document = self.document.copy()
        paper = document.getpixel((560, 200))
        document.paste(tuple(c - 14 for c in paper), (250, 600, 360, 615))
        tinted = ImageChops.multiply(document, Image.new("RGB", document.size, (255, 215, 150)))
        result = self.util.normalize_illumination(tinted)
        background, patch = result.getpixel((560, 200)), result.getpixel((300, 607))
        self.assertLess(max(background) - min(background), 6)
        self.assertGreater(sum(background) - sum(patch), 20)


@unittest.skipUnless(HAS_TORCH, "torch와 torchvision이 필요합니다.")
class MetricsAndPreprocessingTests(unittest.TestCase):
    def test_metrics_separate_type_confusion_from_missed_forgery(self):
        from app.util.license_dataset_util import classification_metrics
        # 정상 2건 중 1건 오탐, 위조 3건 중 1건 미탐, 1건은 다른 위조 유형으로 분류
        metrics = classification_metrics([0, 0, 1, 2, 3], [0, 2, 1, 0, 1])
        self.assertEqual(metrics["false_positive_rate"], 0.5)
        self.assertAlmostEqual(metrics["miss_rate"], 1 / 3)
        self.assertEqual(metrics["accuracy"], 0.4)
        self.assertEqual(metrics["classes"]["replaced_face"]["recall"], 0.0)
        self.assertEqual(sum(map(sum, metrics["confusion_matrix"])), 5)

    def test_preprocessing_shape_and_range(self):
        from app.util.image_transform_util import transform_image_license_vit
        tensor = transform_image_license_vit(Image.new("L", (900, 300), 255))
        self.assertEqual(tuple(tensor.shape), (3, IMAGE_SIZE, IMAGE_SIZE))
        self.assertEqual((tensor.min().item(), tensor.max().item()), (1.0, 1.0))


@unittest.skipUnless(HAS_TRANSFORMERS and dataset.available_fonts(), "transformers와 한글 글꼴이 필요합니다.")
class ModelTests(unittest.TestCase):
    def tiny_model(self, labels=LICENSE_LABELS):
        from transformers import ViTConfig, ViTForImageClassification
        return ViTForImageClassification(ViTConfig(hidden_size=16, num_hidden_layers=1, num_attention_heads=2,
            intermediate_size=32, id2label=dict(enumerate(labels)), label2id={v: i for i, v in enumerate(labels)}))

    def test_train_save_load_and_predict(self):
        from app.service.doctor_license_classifier import DoctorLicenseClassifier
        from test_doctor_license_analyzer import encode
        import train_license_vit
        with tempfile.TemporaryDirectory() as folder:
            data, weights = Path(folder) / "data", Path(folder) / "weights"
            dataset.generate(data, 8, 0, dataset.available_fonts())
            history = train_license_vit.train(self.tiny_model(), data, weights, "cpu", epochs=1, batch_size=8)
            self.assertEqual(len(history), 1)
            classifier = DoctorLicenseClassifier.load(weights, "cpu")
            raw = encode(Image.new("RGB", (300, 200), "white"))
            result = classifier.predict(raw)
            self.assertAlmostEqual(sum(result.scores.values()), 1.0, places=5)
            classifier.min_confidence = 1.01
            self.assertEqual(classifier.predict(raw).label, "undetermined")
            for invalid in [b"", b"not an image", encode(Image.new("RGB", (8, 8)), "GIF")]:
                with self.assertRaises(ValueError):
                    classifier.predict(invalid)

    def test_cached_preprocessing_matches_and_follows_source_changes(self):
        from app.config.license_model import LicensePreprocess
        from app.util.license_dataset_util import LicenseDataset
        settings = LicensePreprocess(rectify=True, normalize=True)
        with tempfile.TemporaryDirectory() as folder:
            data, cache = Path(folder) / "data", Path(folder) / "cache"
            dataset.generate(data, 8, 0, dataset.available_fonts())
            plain, cached = LicenseDataset(data / "val", settings), LicenseDataset(data / "val", settings, cache_dir=cache)
            first, again = cached[0][0], cached[0][0]
            self.assertTrue((first == plain[0][0]).all() and (again == first).all())
            self.assertEqual(len(list(cache.rglob("*.png"))), 1)
            Image.new("RGB", (320, 240), "black").save(cached.items[0][0])
            self.assertFalse((cached[0][0] == first).all())

    def test_wrong_label_order_and_missing_weights_are_rejected(self):
        from app.service.doctor_license_classifier import DoctorLicenseClassifier
        with self.assertRaises(ValueError):
            DoctorLicenseClassifier(self.tiny_model(tuple(reversed(LICENSE_LABELS))))
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(FileNotFoundError):
            DoctorLicenseClassifier.load(Path(folder))


if __name__ == "__main__":
    unittest.main()
