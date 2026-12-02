from datetime import datetime

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgresql import get_postgresql_db
from app.model.calender_model import Calender, CalenderSchedule
from app.model.pregnancy_model import Pregnancy
from app.model.pregnancy_record_model import PregnancyRecord
from app.model.pregnancy_symptom_model import PregnancySymptom
from app.model.prenatal_record_model import PrenatalRecord


class CalenderRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # 본인 소유의 임신 정보 조회
    async def find_owned_pregnancy(self, pregnancy_id: int, user_id: int) -> Pregnancy | None:
        return await self.db.scalar(select(Pregnancy).where(
            Pregnancy.id == pregnancy_id, Pregnancy.user_id == user_id,
        ))

    # 일정 단건 조회: (일정, 소속 캘린더) — 임신 정보 범위 안에서만
    async def find_schedule(self, pregnancy_id: int, schedule_id: int):
        row = (await self.db.execute(
            select(CalenderSchedule, Calender)
            .join(Calender, CalenderSchedule.calender_id == Calender.id)
            .where(CalenderSchedule.id == schedule_id, Calender.pregnancy_id == pregnancy_id)
        )).first()
        return None if row is None else (row[0], row[1])

    # 캘린더(날짜 하루) 행을 찾고 없으면 만든다. 동시 요청에서도 중복되지 않도록 ON CONFLICT를 사용한다.
    async def get_or_create_calender(self, pregnancy_id: int, day_start: datetime) -> Calender:
        await self.db.execute(
            pg_insert(Calender).values(pregnancy_id=pregnancy_id, calender_date=day_start)
            .on_conflict_do_nothing(constraint="uq_calender_pregnancy_date")
        )
        return await self.db.scalar(select(Calender).where(
            Calender.pregnancy_id == pregnancy_id, Calender.calender_date == day_start,
        ))

    # 기간 [start, end) 에 속한 날짜의 일정 조회 (일정은 소속 캘린더의 calender_date 기준)
    async def find_schedules_between(self, pregnancy_id: int, start: datetime, end: datetime) -> list[CalenderSchedule]:
        result = await self.db.scalars(
            select(CalenderSchedule)
            .join(Calender, CalenderSchedule.calender_id == Calender.id)
            .where(Calender.pregnancy_id == pregnancy_id, Calender.calender_date >= start, Calender.calender_date < end)
            .order_by(CalenderSchedule.calender_schedule_time, CalenderSchedule.id)
        )
        return list(result)

    # 기간 [start, end) 의 병원 검진 기록 조회 (pren_record_visited_at 기준)
    async def find_prenatal_records_between(self, pregnancy_id: int, start: datetime, end: datetime) -> list[PrenatalRecord]:
        result = await self.db.scalars(
            select(PrenatalRecord)
            .where(
                PrenatalRecord.pregnancy_id == pregnancy_id,
                PrenatalRecord.pren_record_visited_at >= start, PrenatalRecord.pren_record_visited_at < end,
            )
            .order_by(PrenatalRecord.pren_record_visited_at, PrenatalRecord.id)
        )
        return list(result)

    # 기간 [start, end) 의 증상 일지 조회 (preg_record_date 기준) + 증상 종류
    async def find_symptom_records_between(self, pregnancy_id: int, start: datetime, end: datetime):
        records = list(await self.db.scalars(
            select(PregnancyRecord)
            .where(
                PregnancyRecord.pregnancy_id == pregnancy_id,
                PregnancyRecord.preg_record_date >= start, PregnancyRecord.preg_record_date < end,
            )
            .order_by(PregnancyRecord.preg_record_date, PregnancyRecord.id)
        ))
        if not records:
            return []
        rows = await self.db.execute(
            select(PregnancySymptom.pregnancy_record_id, PregnancySymptom.preg_symptoms_type)
            .where(PregnancySymptom.pregnancy_record_id.in_([r.id for r in records]))
            .order_by(PregnancySymptom.id)
        )
        symptoms: dict[int, list[str]] = {}
        for record_id, symptom_type in rows:
            symptoms.setdefault(record_id, []).append(symptom_type)
        return [(record, symptoms.get(record.id, [])) for record in records]

    # 일정 추가 (저장은 save에서 한 번에)
    async def add_schedule(self, calender_id: int, **values) -> CalenderSchedule:
        schedule = CalenderSchedule(calender_id=calender_id, **values)
        self.db.add(schedule)
        await self.db.flush()
        return schedule

    # 일정 수정 (전달된 필드만, 저장은 save에서 한 번에)
    async def update_schedule(self, schedule: CalenderSchedule, **values) -> CalenderSchedule:
        for key, value in values.items():
            setattr(schedule, key, value)
        await self.db.flush()
        return schedule

    async def delete_schedule(self, schedule: CalenderSchedule) -> None:
        await self.db.delete(schedule)
        await self.db.flush()

    # 일정이 하나도 남지 않은 캘린더(날짜) 행 정리
    async def delete_calender_if_empty(self, calender_id: int) -> None:
        remaining = await self.db.scalar(
            select(func.count()).select_from(CalenderSchedule).where(CalenderSchedule.calender_id == calender_id))
        if remaining == 0:
            calender = await self.db.get(Calender, calender_id)
            if calender is not None:
                await self.db.delete(calender)
                await self.db.flush()

    async def save(self, schedule: CalenderSchedule | None = None) -> None:
        await self.db.commit()
        if schedule is not None:
            await self.db.refresh(schedule)


def get_calender_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return CalenderRepository(db)
