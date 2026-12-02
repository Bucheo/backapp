"""캘린더 권한·날짜 경계·일정 이동·읽기 전용 기록 조회 검사. 실회원 데이터는 쓰지 않습니다."""
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException
from pydantic import ValidationError

from app.schema.calender_schema import CalenderScheduleCreateDTO, CalenderScheduleUpdateDTO
from app.service.calender_service import CalenderService, KST


def future(days=3):
    return datetime.now(KST).replace(hour=15, minute=0, second=0, microsecond=0) + timedelta(days=days)


def day_start(value):
    return datetime(value.year, value.month, value.day, tzinfo=KST)


def schedule(**changes):
    return SimpleNamespace(**(dict(id=5, calender_id=1, calender_schedule_time=future(),
        calender_schedule_title="진료", calender_schedule_memo=None, calender_place="병원", calender_push=False) | changes))


class CalenderServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.old_day = SimpleNamespace(id=1, calender_date=day_start(future()))
        self.repo = SimpleNamespace(
            find_owned_pregnancy=AsyncMock(return_value=SimpleNamespace(
                id=11, user_id=7, pregnancy_status="PREBIRTH", pregnancy_ended_on=None)),
            find_schedule=AsyncMock(return_value=(schedule(), self.old_day)),
            get_or_create_calender=AsyncMock(side_effect=lambda pid, start: SimpleNamespace(id=2, calender_date=start)),
            add_schedule=AsyncMock(side_effect=lambda cid, **v: schedule(calender_id=cid, **v)),
            update_schedule=AsyncMock(side_effect=lambda s, **v: schedule(**v)),
            delete_schedule=AsyncMock(),
            delete_calender_if_empty=AsyncMock(),
            find_schedules_between=AsyncMock(return_value=[]),
            find_prenatal_records_between=AsyncMock(return_value=[]),
            find_symptom_records_between=AsyncMock(return_value=[]),
            save=AsyncMock(),
        )
        self.service = CalenderService(self.repo)

    async def test_other_users_pregnancy_is_404_and_nothing_is_read(self):
        self.repo.find_owned_pregnancy.return_value = None
        with self.assertRaises(HTTPException) as error:
            await self.service.get_day(99, 11, date(2026, 12, 5))
        self.assertEqual(error.exception.status_code, 404)
        self.repo.find_schedules_between.assert_not_awaited()
        self.repo.find_prenatal_records_between.assert_not_awaited()

    async def test_day_uses_korean_day_bounds_for_all_three_sources(self):
        await self.service.get_day(7, 11, date(2026, 12, 5))
        start, end = datetime(2026, 12, 5, tzinfo=KST), datetime(2026, 12, 6, tzinfo=KST)
        self.repo.find_schedules_between.assert_awaited_once_with(11, start, end)
        self.repo.find_prenatal_records_between.assert_awaited_once_with(11, start, end)
        self.repo.find_symptom_records_between.assert_awaited_once_with(11, start, end)

    async def test_day_returns_only_id_and_title_of_records(self):
        visited = datetime(2026, 12, 5, 10, tzinfo=KST)
        self.repo.find_prenatal_records_between.return_value = [SimpleNamespace(
            id=1, pren_record_title="산전 검진", pren_record_visited_at=visited, pren_record_examination_notes="정상")]
        self.repo.find_symptom_records_between.return_value = [(SimpleNamespace(
            id=2, preg_record_date=visited, preg_record_memo="두통"), ["HEADACHE"])]
        data = await self.service.get_day(7, 11, date(2026, 12, 5))
        self.assertEqual(data.prenatal_records[0].model_dump(), {"id": 1, "pren_record_title": "산전 검진"})
        self.assertEqual(data.symptom_records[0].model_dump(), {"id": 2, "symptoms": ["HEADACHE"]})

    async def test_month_december_rolls_over_year_and_marks_dates(self):
        self.repo.find_prenatal_records_between.return_value = [
            SimpleNamespace(id=1, pren_record_title="산전 검진", pren_record_visited_at=datetime(2026, 12, 31, 23, 30, tzinfo=KST))]
        data = await self.service.get_month(7, 11, 2026, 12)
        self.repo.find_schedules_between.assert_awaited_once_with(11, datetime(2026, 12, 1, tzinfo=KST), datetime(2027, 1, 1, tzinfo=KST))
        self.assertEqual(data.prenatal_records[0].model_dump(), {"id": 1, "pren_record_title": "산전 검진", "date": date(2026, 12, 31)})

    async def test_create_links_schedule_to_calender_of_its_korean_day(self):
        time = datetime.now(KST).replace(hour=23, minute=30) + timedelta(days=2)
        await self.service.create(7, 11, CalenderScheduleCreateDTO(calender_schedule_time=time, calender_schedule_title="초음파"))
        self.repo.get_or_create_calender.assert_awaited_once_with(11, day_start(time))
        self.assertEqual(self.repo.add_schedule.await_args.args, (2,))
        self.repo.save.assert_awaited_once()

    async def test_ended_pregnancy_rejects_writes_but_allows_reads(self):
        self.repo.find_owned_pregnancy.return_value = SimpleNamespace(
            id=11, user_id=7, pregnancy_status="BIRTH", pregnancy_ended_on=datetime(2026, 11, 1, tzinfo=KST))
        with self.assertRaises(HTTPException) as error:
            await self.service.create(7, 11, CalenderScheduleCreateDTO(calender_schedule_time=future(), calender_schedule_title="진료"))
        self.assertEqual(error.exception.status_code, 409)
        self.repo.add_schedule.assert_not_awaited()
        await self.service.get_month(7, 11, 2026, 12)

    async def test_update_only_sends_given_fields_and_ignores_null_for_required(self):
        dto = CalenderScheduleUpdateDTO(calender_schedule_memo="메모", calender_schedule_title=None, calender_push=None)
        await self.service.update(7, 11, 5, dto)
        self.assertEqual(self.repo.update_schedule.await_args.kwargs, {"calender_schedule_memo": "메모"})
        self.repo.get_or_create_calender.assert_not_awaited()
        self.repo.delete_calender_if_empty.assert_not_awaited()

    async def test_update_same_day_keeps_calender(self):
        time = self.old_day.calender_date + timedelta(hours=20)
        await self.service.update(7, 11, 5, CalenderScheduleUpdateDTO(calender_schedule_time=time))
        self.repo.get_or_create_calender.assert_not_awaited()
        self.assertNotIn("calender_id", self.repo.update_schedule.await_args.kwargs)

    async def test_update_to_other_day_moves_schedule_and_cleans_old_calender(self):
        time = self.old_day.calender_date + timedelta(days=2, hours=9)
        self.repo.update_schedule.side_effect = lambda s, **v: schedule(**v)
        await self.service.update(7, 11, 5, CalenderScheduleUpdateDTO(calender_schedule_time=time))
        self.repo.get_or_create_calender.assert_awaited_once_with(11, day_start(time))
        self.assertEqual(self.repo.update_schedule.await_args.kwargs["calender_id"], 2)
        self.repo.delete_calender_if_empty.assert_awaited_once_with(1)

    async def test_update_of_missing_schedule_is_404(self):
        self.repo.find_schedule.return_value = None
        with self.assertRaises(HTTPException) as error:
            await self.service.update(7, 11, 5, CalenderScheduleUpdateDTO(calender_schedule_memo="x"))
        self.assertEqual(error.exception.status_code, 404)

    async def test_delete_checks_ownership_and_cleans_empty_calender(self):
        await self.service.delete(7, 11, 5)
        self.repo.find_schedule.assert_awaited_once_with(11, 5)
        self.repo.delete_schedule.assert_awaited_once()
        self.repo.delete_calender_if_empty.assert_awaited_once_with(1)
        self.repo.save.assert_awaited_once()


class CalenderSchemaTests(unittest.TestCase):
    def test_past_time_is_rejected(self):
        with self.assertRaises(ValidationError):
            CalenderScheduleCreateDTO(calender_schedule_time=datetime.now(KST) - timedelta(hours=1), calender_schedule_title="진료")

    def test_naive_datetime_is_treated_as_kst(self):
        value = (datetime.now(KST) + timedelta(days=2)).replace(tzinfo=None)
        self.assertEqual(CalenderScheduleCreateDTO(calender_schedule_time=value, calender_schedule_title="진료").calender_schedule_time.utcoffset(), timedelta(hours=9))


if __name__ == "__main__":
    unittest.main()
