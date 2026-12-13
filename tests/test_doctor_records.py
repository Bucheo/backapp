import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock, Mock, patch
from sqlalchemy.exc import IntegrityError
from app.model.reservation_model import Reservation
from app.model.user_notification_model import UserNotification
from fastapi import HTTPException
from pydantic import ValidationError
from app.schema.doctor_record_schema import DoctorRecordCreateDTO, RiskReviewUpdateDTO
from app.service.doctor_record_service import DoctorRecordService, prediction_data


def payload(**changes):
    return dict(submission_key=str(uuid4()), visit_date="2026-10-01", title="검증용 검진",
        feature_schema_version="draft-v1", features={"maternal_age_years": 34}) | changes


class DoctorRecordTests(unittest.IsolatedAsyncioTestCase):
    def test_optional_next_visit_requires_timezone_and_valid_fields(self):
        self.assertIsNone(DoctorRecordCreateDTO(**payload()).next_appointment)
        for appointment in (
            {"scheduled_at": "2026-12-02T10:00", "title": "다음 검진"},
            {"scheduled_at": "2026-12-02T10:00+09:00", "title": " "},
        ):
            with self.assertRaises(ValidationError):
                DoctorRecordCreateDTO(**payload(next_appointment=appointment))

    async def test_combined_record_and_appointment_failure_rolls_back(self):
        added = []
        db = SimpleNamespace(scalar=AsyncMock(return_value=None), add=added.append,
            flush=AsyncMock(), commit=AsyncMock(side_effect=IntegrityError("commit", {}, Exception())),
            rollback=AsyncMock())
        service = DoctorRecordService(db)
        background = Mock()
        service.require_care = AsyncMock(return_value=SimpleNamespace(id=2, user_id=7))
        values = DoctorRecordCreateDTO(**payload(next_appointment={
            "scheduled_at": datetime.now(timezone.utc)+timedelta(days=1), "title": "다음 검진",
        }))
        with patch("app.service.doctor_record_service.record_snapshot", return_value={}):
            with self.assertRaises(HTTPException) as raised:
                await service.create(1, 2, values, background)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertTrue(any(isinstance(row, Reservation) for row in added))
        self.assertEqual({row.notification_type for row in added if isinstance(row, UserNotification)},
                         {"PRENATAL_RECORD_CREATED", "APPOINTMENT_CREATED"})
        db.rollback.assert_awaited_once()
        background.add_task.assert_not_called()

    async def test_record_notification_links_to_saved_record_and_is_not_duplicated(self):
        added = []
        background = Mock()

        async def flush():
            added[0].id = 30

        async def commit():
            background.add_task.assert_not_called()
            for row in added:
                if isinstance(row, UserNotification):
                    row.id = 60

        db = SimpleNamespace(add=added.append, scalar=AsyncMock(return_value=None),
            scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: ["NOT_CONFIGURED", "NOT_CONFIGURED"])),
            flush=AsyncMock(side_effect=flush), commit=AsyncMock(side_effect=commit))
        service = DoctorRecordService(db)
        service.require_care = AsyncMock(return_value=SimpleNamespace(id=2, user_id=7))
        values = DoctorRecordCreateDTO(**payload())
        with patch("app.service.doctor_record_service.record_snapshot", return_value={}):
            first = await service.create(1, 2, values, background)
            db.scalar.return_value = added[0]
            retry = await service.create(1, 2, values, background)
        self.assertEqual(first, retry)
        notice, = (row for row in added if isinstance(row, UserNotification))
        self.assertEqual((notice.user_id, notice.notification_type, notice.link),
                         (7, "PRENATAL_RECORD_CREATED", "/pregnancies/2/records/30"))
        background.add_task.assert_called_once()
        self.assertEqual(background.add_task.call_args.args[1:3], (7, 60))

    async def test_recent_records_are_personal_managed_and_ordered(self):
        row = SimpleNamespace(id=9, pregnancy_id=2, pren_record_title="검진",
            pren_record_visited_at=datetime.now(timezone.utc), user_name="시연산모")
        db = SimpleNamespace(scalar=AsyncMock(return_value=12),
            execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [row])))
        result = await DoctorRecordService(db).recent_records(32, page=3, page_size=4)
        self.assertEqual((result["total"], result["page"], result["limit"]), (12, 3, 4))
        self.assertIn(8, db.execute.call_args.args[0].compile().params.values())
        self.assertEqual(result["items"][0]["mother_name"], "시연산모")
        query = str(db.execute.call_args.args[0])
        self.assertIn("prenatal_records.doctor_id =", query)
        self.assertIn("pregnancy_care_links.preg_care_link_status IS true", query)
        self.assertIn("users.user_deleted_at IS NULL", query)
        self.assertIn("pren_record_visited_at DESC", query)

    async def test_record_link_lands_on_the_page_containing_the_record(self):
        target = SimpleNamespace(id=3, pren_record_visited_at=datetime.now(timezone.utc))
        db = SimpleNamespace(
            scalar=AsyncMock(side_effect=[target, 125, 122]),
            scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [target])),
        )
        service = DoctorRecordService(db)
        service.require_care = AsyncMock()
        service.serialize_records = AsyncMock(return_value=[{"id": target.id}])

        result = await service.records(32, 2, page=1, page_size=8, record_id=target.id)

        self.assertEqual((result["page"], result["total"], result["records"]), (16, 125, [{"id": 3}]))
        self.assertIn(120, db.scalars.call_args.args[0].compile().params.values())
        count_newer = str(db.scalar.call_args.args[0])
        self.assertIn("(prenatal_records.pren_record_visited_at, prenatal_records.id) >", count_newer)

    def test_target_and_unknown_features_are_rejected(self):
        for key in ("risk_level", "preterm", "birth_weight", "unknown"):
            with self.assertRaises(ValidationError):
                DoctorRecordCreateDTO(**payload(features={key: 1}))

    def test_client_cannot_set_prediction_or_owner(self):
        for key in ("doctor_id", "probability", "score_0_100", "prediction_status"):
            with self.assertRaises(ValidationError):
                DoctorRecordCreateDTO(**(payload() | {key: 1}))

    def test_missing_and_zero_remain_distinct(self):
        values = DoctorRecordCreateDTO(**payload(features={"parity": 0, "maternal_weight_kg": None}))
        self.assertEqual(values.features["parity"], 0)
        self.assertIsNone(values.features["maternal_weight_kg"])
        self.assertNotIn("systolic_bp_mmhg", values.features)

    def test_invalid_numeric_values_are_rejected(self):
        for value in (True, "120", float("nan"), float("inf"), -1, 401):
            with self.assertRaises(ValidationError):
                DoctorRecordCreateDTO(**payload(features={"systolic_bp_mmhg": value}))

    def test_unconfirmed_source_codes_are_not_interpreted(self):
        with self.assertRaises(ValidationError):
            DoctorRecordCreateDTO(**payload(features={"urine_albumin_code": 0}))
        self.assertIsNone(DoctorRecordCreateDTO(**payload(features={"urine_albumin_code": None})).features["urine_albumin_code"])

    def test_future_visit_is_rejected(self):
        with self.assertRaises(ValidationError):
            DoctorRecordCreateDTO(**payload(visit_date=(datetime.now(timezone.utc) + timedelta(days=2)).date()))

    def test_unconfigured_prediction_has_no_fabricated_output(self):
        result = prediction_data(None, "MATERNAL")
        self.assertEqual(result["status"], "NOT_CONFIGURED")
        for key in ("probability", "score_0_100", "model_version", "predicted_at", "explanation"):
            self.assertIsNone(result[key])

    def test_delivery_date_uses_korean_visit_date_and_saved_model_input(self):
        run = SimpleNamespace(
            id=1, record_version=1, status="SUCCEEDED", feature_schema_version="draft-v1",
            created_at=datetime(2026, 12, 7, 15, tzinfo=timezone.utc), model_version="preterm-test",
            output_kind="RISK_INDEX", output_definition=None, probability=None, score_0_100=59.1,
            predicted_at=None, explanation_payload=None,
            input_snapshot={"검진일수_LMP기준": 240}, result_payload={"predicted_delivery_weeks": 36.4},
        )
        self.assertEqual(
            prediction_data(run, "PRETERM", run.created_at)["predicted_delivery_date"], "2026-12-23"
        )
        run.input_snapshot = {}
        self.assertIsNone(prediction_data(run, "PRETERM", run.created_at)["predicted_delivery_date"])

    def test_unknown_review_actions_are_rejected(self):
        with self.assertRaises(ValidationError):
            RiskReviewUpdateDTO(expected_version=1, checked_items=["prescribe_medication"])

    async def test_unlinked_doctor_cannot_access_records(self):
        db = SimpleNamespace(scalar=AsyncMock(return_value=None))
        with self.assertRaises(HTTPException) as caught:
            await DoctorRecordService(db).require_care(1, 1)
        self.assertEqual(caught.exception.status_code, 404)

    async def test_ended_pregnancy_is_readonly(self):
        pregnancy = SimpleNamespace(user_id=1, pregnancy_status="BIRTH", pregnancy_ended_on=datetime.now(timezone.utc))
        db = SimpleNamespace(scalar=AsyncMock(side_effect=[SimpleNamespace(id=1), pregnancy]),
            get=AsyncMock(return_value=SimpleNamespace(user_status=True, user_deleted_at=None)))
        with self.assertRaises(HTTPException) as caught:
            await DoctorRecordService(db).require_care(1, 1, write=True)
        self.assertEqual(caught.exception.status_code, 409)
