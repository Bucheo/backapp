import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import ExifTags, Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import evaluate_license_analyzer as evaluation
from test_doctor_license_analyzer import document, encode


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, data):
        path = self.root / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_wilson_interval_contains_rate_and_stays_in_range(self):
        for hits, total in [(0, 20), (10, 20), (20, 20)]:
            low, high = evaluation.wilson(hits, total)
            self.assertTrue(0 <= low <= hits / total + 1e-9 and hits / total - 1e-9 <= high <= 1)
        self.assertGreater(evaluation.wilson(0, 20)[1], 0.1)

    def test_labeled_folders_report_rates_per_condition(self):
        exif = Image.Exif()
        exif[ExifTags.Base.Software] = "GIMP 2.10"
        self.write("clean/phone/a.jpg", encode(document(0), quality=90))
        self.write("clean/phone/broken.jpg", b"not an image")
        self.write("tampered/editor/b.jpg", encode(document(1), quality=90, exif=exif))
        self.write("tampered/editor/c.jpg", encode(document(2), quality=90))
        summary = evaluation.run(self.root / "data", self.root / "out")
        rows = {(row["label"], row["condition"]): row for row in summary}
        clean, edited = rows["clean", "phone"], rows["tampered", "editor"]
        self.assertEqual((clean["images"], clean["unavailable"], clean["analyzed"], clean["flagged"]), (2, 1, 1, 0))
        self.assertEqual((edited["flagged"], edited["analyzed"], edited["metadata_flagged"], edited["rate"]), (1, 2, 1, 0.5))
        self.assertIsNone(edited["localized"])
        self.assertIn("탐지율: 1/2 (50.0%)", (self.root / "out" / "report.md").read_text(encoding="utf-8"))
        saved = json.loads((self.root / "out" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["sources"], 4)

    def test_synthesis_is_reproducible_and_changes_only_the_reported_box(self):
        for seed in range(2):
            self.write(f"scan/{seed}.jpg", encode(document(seed), quality=80))
        first = evaluation.run(self.root / "data", self.root / "one", synthesize_edits=True)
        second = evaluation.run(self.root / "data", self.root / "two", synthesize_edits=True)
        self.assertEqual(first, second)
        variants = 1 + len(evaluation.SAVE_QUALITIES) + 1 + len(evaluation.TAMPER_KINDS) * len(evaluation.SAVE_QUALITIES)
        self.assertEqual(len(first), variants)
        self.assertTrue(all(row["images"] == 2 for row in first))
        image = document(0)
        for kind in evaluation.TAMPER_KINDS:
            edited, (x, y, w, h) = evaluation.tamper(image, document(1), kind, evaluation.random.Random(kind))
            restored = edited.copy()
            restored.paste(image.crop((x, y, x + w, y + h)), (x, y))
            self.assertEqual(restored.tobytes(), image.tobytes(), kind)
            self.assertNotEqual(edited.tobytes(), image.tobytes(), kind)

    def test_empty_folder_is_reported(self):
        with self.assertRaises(SystemExit):
            evaluation.run(self.root, self.root / "out")


if __name__ == "__main__":
    unittest.main()
