import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.doctor_patient_api import active_mother
from app.api.user_api import router
from app.infrastructure.postgresql import get_postgresql_db
from app.service.appointment_reminder_service import claim_reminder, due_reminders, send_due_reminders
from app.service.doctor_patient_service import KST


def at(hour, minute=0):
    return datetime(2026, 12, 8, hour, minute, tzinfo=KST)


class ReminderTimeTests(unittest.TestCase):
    def test_visit_uses_only_eight_am_in_korea(self):
        visit = at(15, 30)
        created = at(8) - timedelta(days=1)
        self.assertEqual(
            list(due_reminders(at(8).astimezone(timezone.utc), visit, created)),
            [("SAME_DAY", at(0))],
        )
        self.assertEqual(list(due_reminders(at(7, 59), visit, created)), [])
        self.assertEqual(list(due_reminders(at(8, 5), visit, created)), [])
        self.assertEqual(list(due_reminders(at(9), visit, created)), [])
        self.assertEqual(list(due_reminders(at(14, 30), visit, created)), [])

    def test_early_visit_and_late_registration(self):
        self.assertEqual(list(due_reminders(at(8), at(8, 30), at(0))), [("SAME_DAY", at(0))])
        self.assertEqual(list(due_reminders(at(8), at(8), at(0))), [])
        self.assertEqual(list(due_reminders(at(8), at(7, 30), at(0))), [])
        self.assertEqual(list(due_reminders(at(8, 2), at(15), at(8, 1))), [])

    def test_reminder_link_resolves_current_date_and_scopes_to_owner(self):
        visit = SimpleNamespace(pregnancy_id=20, reservations_date=at(14))
        result = SimpleNamespace(one_or_none=lambda: (visit, 7))
        db = SimpleNamespace(execute=AsyncMock(return_value=result))
        app = FastAPI()
        app.include_router(router, prefix="/users")
        app.dependency_overrides[active_mother] = lambda: SimpleNamespace(id=7)
        app.dependency_overrides[get_postgresql_db] = lambda: db
        with TestClient(app) as client:
            path = "/users/me/appointment-reminders/42"
            response = client.get(path)
            self.assertEqual(response.json()["data"]["link"], "/pregnancies/20/calenders?date=2026-12-08")
            statement = db.execute.call_args.args[0]
            self.assertEqual(statement.compile().params["user_id_1"], 7)
            self.assertIn("reservations.reservation_status =", str(statement))
            db.execute.return_value = SimpleNamespace(one_or_none=lambda: None)
            self.assertEqual(client.get(path).status_code, 404)


class ReminderClaimTests(unittest.IsolatedAsyncioTestCase):
    async def test_dispatcher_skips_database_outside_the_morning_window(self):
        with patch("app.service.appointment_reminder_service.AsyncSessionLocal") as session:
            await send_due_reminders(at(7, 59))
            await send_due_reminders(at(8, 5))
            await send_due_reminders(at(14, 30))
        session.assert_not_called()

    async def test_cancelled_or_rescheduled_visit_is_skipped_and_conflicting_claim_does_not_send(self):
        visit = SimpleNamespace(reservations_date=at(15), reservation_created_at=at(0))
        db = SimpleNamespace(
            execute=AsyncMock(side_effect=[
                SimpleNamespace(one_or_none=lambda: None),
                SimpleNamespace(one_or_none=lambda: (visit, 7)),
            ]),
            scalar=AsyncMock(return_value=None),
            commit=AsyncMock(),
        )
        session = MagicMock()
        session.__aenter__.return_value = db
        now = at(8).astimezone(timezone.utc)
        with patch("app.service.appointment_reminder_service.AsyncSessionLocal", return_value=session), patch(
            "app.service.appointment_reminder_service.datetime",
        ) as datetime_mock:
            datetime_mock.now.return_value = now
            datetime_mock.combine.side_effect = datetime.combine
            self.assertIsNone(await claim_reminder(42, at(15), "SAME_DAY", at(0)))
            db.scalar.assert_not_awaited()
            self.assertIsNone(await claim_reminder(42, at(15), "SAME_DAY", at(0)))
        self.assertIn("ON CONFLICT DO NOTHING", str(db.scalar.call_args.args[0]))
