"""합성 이미지와 가짜 분류기만 사용합니다."""
import asyncio
import io
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import UploadFile
from PIL import ExifTags, Image

from app.model.doctor_license_analysis_model import DoctorLicenseAnalysis
from app.schema.doctor_license_analysis_schema import LicenseClassificationDTO
from app.schema.doctor_auth_schema import DoctorSocialIdentityDTO
from app.schema.doctor_verification_schema import DoctorApplicationDTO
from app.service import doctor_license_review_aid as review
from app.service.doctor_license_storage import normalize_license
from app.service.doctor_verification_service import DoctorVerificationService
from test_doctor_verification import FakeDB, application


def photo(software=None):
    exif = Image.Exif()
    if software:
        exif[ExifTags.Base.Software] = software
    output = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(output, "JPEG", exif=exif)
    return output.getvalue()


def classifier(label):
    scores = {"normal": 0.25, "fake_document": 0.25, "tampered_info": 0.25, "replaced_face": 0.25}
    result = LicenseClassificationDTO(label=label, label_name=label, scores=scores)
    return SimpleNamespace(predict=lambda raw: result)


class ReviewAidTests(unittest.TestCase):
    def setUp(self):
        review._classifiers.clear()

    def test_model_is_skipped_unless_configured_and_ela_is_not_run(self):
        loader = unittest.mock.Mock()
        result = review.DoctorLicenseReviewAid("  ", loader).analyze_sync(photo())
        self.assertEqual((result.level, result.model.status), ("NO_SIGNAL", "SKIPPED"))
        self.assertEqual(result.metadata.stages, {"metadata": "DONE"})
        loader.assert_not_called()

    def test_levels_follow_metadata_and_model(self):
        for label, software, expected in [("normal", None, "NO_SIGNAL"), ("tampered_info", None, "REVIEW"),
                ("undetermined", None, "UNAVAILABLE"), ("normal", "GIMP 2.10", "REVIEW")]:
            review._classifiers.clear()
            aid = review.DoctorLicenseReviewAid("weights/test", lambda path: classifier(label))
            result = aid.analyze_sync(photo(software))
            self.assertEqual((result.level, result.model.status, result.model.version),
                (expected, "DONE", "test"), (label, software))

    def test_model_failure_is_reported_retried_and_not_leaked(self):
        loader = unittest.mock.Mock(side_effect=[ImportError("private path"), classifier("normal")])
        aid = review.DoctorLicenseReviewAid("weights/test", loader)
        with self.assertLogs(review.logger, "ERROR") as logs:
            first = aid.analyze_sync(photo())
        self.assertEqual((first.level, first.model.status), ("UNAVAILABLE", "FAILED"))
        self.assertNotIn("private path", " ".join(logs.output) + first.model_dump_json())
        self.assertEqual(aid.analyze_sync(photo()).model.status, "DONE")
        aid.analyze_sync(photo())
        self.assertEqual(loader.call_count, 2)

    def test_slow_analysis_becomes_unavailable(self):
        aid = review.DoctorLicenseReviewAid("weights/test", lambda path: time.sleep(0.5), timeout=0.05)
        with self.assertLogs(review.logger, "ERROR"):
            result = asyncio.run(aid.analyze(photo()))
        self.assertEqual(result.level, "UNAVAILABLE")


class SubmissionTests(unittest.TestCase):
    identity = DoctorSocialIdentityDTO(doctor_provider="NAVER", doctor_provider_id="verified-provider-id",
        doctor_email="test@example.invalid")

    def submit(self, db, raw, aid):
        stored = []

        async def upload(file):
            stored.append(normalize_license(await file.read()))
            return "test-key"

        storage = SimpleNamespace(upload=upload, delete=AsyncMock())
        doctor = asyncio.run(DoctorVerificationService(db, storage, aid).submit(self.identity,
            DoctorApplicationDTO(**application()), UploadFile(filename="a.jpg", file=io.BytesIO(raw))))
        return doctor, storage, stored

    def test_original_is_analyzed_and_result_saved_for_the_submission(self):
        db = FakeDB()
        doctor, _, stored = self.submit(db, photo("Adobe Photoshop 25.0"), review.DoctorLicenseReviewAid())
        row = db.added[-1]
        self.assertIsInstance(row, DoctorLicenseAnalysis)
        self.assertEqual((row.doctor_id, row.submission_version, row.level), (doctor.id, 1, "REVIEW"))
        self.assertEqual(row.result["metadata"]["reasons"][0]["code"], "EDITING_SOFTWARE")
        # 저장본에는 메타데이터가 남지 않습니다.
        self.assertNotIn(b"Photoshop", stored[0])
        self.assertEqual(db.commit.await_count, 2)

    def test_result_save_failure_keeps_the_submission(self):
        db = FakeDB()
        db.commit.side_effect = [None, RuntimeError("analysis table unavailable")]
        with self.assertLogs("app.service.doctor_verification_service", "ERROR"):
            doctor, storage, _ = self.submit(db, photo(), review.DoctorLicenseReviewAid())
        self.assertEqual(doctor.doctor_review_status, "PENDING")
        storage.delete.assert_not_awaited()
        db.rollback.assert_awaited_once()

    def test_analysis_never_approves_or_rejects(self):
        review._classifiers.clear()
        aid = review.DoctorLicenseReviewAid("weights/test", lambda path: classifier("fake_document"))
        doctor, _, _ = self.submit(FakeDB(), photo(), aid)
        self.assertEqual((doctor.doctor_review_status, doctor.doctor_verification_status), ("PENDING", False))


if __name__ == "__main__":
    unittest.main()
