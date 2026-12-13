"""의료진 본인이 수락한 임신의 수기 방문 일정. 병원 예약 확정/진료 완료를 뜻하지 않습니다."""
import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from app.model.reservation_model import Reservation as R
from app.model.pregnancy_model import Pregnancy as P
from app.model.user_model import User
from app.model.pregnancy_care_link_model import PregnancyCareLink as Link
from app.service.doctor_record_service import DoctorRecordService
from app.service.doctor_patient_service import KST, pregnancy_active
from app.service.appointment_notification_service import add_appointment_notification, deliver_appointment_push


def appointment_data(row):
    return {"id": row.id, "pregnancy_id": row.pregnancy_id,
        "scheduled_at": row.reservations_date.astimezone(KST).isoformat(),
        "title": row.reservations_about, "memo": row.reservation_memo,
        "maternal_memo": getattr(row, "maternal_memo", None),
        "maternal_place": getattr(row, "maternal_place", None),
        "created_by_mother": getattr(row, "created_by_mother", False),
        "status": row.reservation_status, "version": row.reservation_version,
        "updated_at": row.reservation_updated_at.isoformat(),
        "cancelled_at": row.reservation_cancelled_at.isoformat() if row.reservation_cancelled_at else None}


def fingerprint(values):
    payload = {"scheduled_at": values.scheduled_at.astimezone(timezone.utc).isoformat(),
        "title": values.title, "memo": values.memo}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def require_future(value):
    if value <= datetime.now(timezone.utc):
        raise HTTPException(422, "방문 일시는 현재보다 이후로 선택해 주세요.")


class DoctorAppointmentService:
    def __init__(self, db):
        self.db = db
        self.care = DoctorRecordService(db)

    async def create(self, doctor_id, pregnancy_id, values, background=None):
        pregnancy = await self.care.require_care(doctor_id, pregnancy_id, write=True)
        key, digest = str(values.submission_key), fingerprint(values)
        existing = await self.db.scalar(select(R).where(R.doctor_id == doctor_id, R.submission_key == key))
        if existing:
            if existing.pregnancy_id != pregnancy_id or existing.payload_hash != digest:
                raise HTTPException(409, "다른 내용에 사용된 저장 요청입니다.")
            return appointment_data(existing)
        require_future(values.scheduled_at)
        row = R(doctor_id=doctor_id, pregnancy_id=pregnancy_id, reservations_date=values.scheduled_at,
            reservations_about=values.title, reservation_memo=values.memo,
            submission_key=key, payload_hash=digest)
        self.db.add(row)
        notice = add_appointment_notification(self.db, pregnancy, values.scheduled_at)
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "이미 처리된 요청입니다. 일정 목록을 확인해 주세요.") from None
        await self.db.refresh(row)
        if background is not None:
            background.add_task(deliver_appointment_push, notice.user_id, notice.id)
        return appointment_data(row)

    async def change(self, doctor_id, pregnancy_id, appointment_id, values, cancel=False):
        await self.care.require_care(doctor_id, pregnancy_id, write=True)
        row = await self.db.scalar(select(R).where(R.id == appointment_id, R.doctor_id == doctor_id,
            R.pregnancy_id == pregnancy_id).with_for_update())
        if not row:
            raise HTTPException(404, "본인이 등록한 방문 일정을 찾을 수 없습니다.")
        if row.reservation_version != values.expected_version:
            raise HTTPException(409, "일정이 변경됐습니다. 목록을 새로 확인해 주세요.")
        if row.reservation_status != "SCHEDULED":
            raise HTTPException(409, "취소된 일정은 변경할 수 없습니다.")
        if cancel:
            row.reservation_status = "CANCELLED"
            row.reservation_cancelled_at = datetime.now(timezone.utc)
        else:
            if not getattr(row, "created_by_mother", False):
                require_future(values.scheduled_at)
                row.reservations_date = values.scheduled_at
                row.reservations_about = values.title
            row.reservation_memo = values.memo
        row.reservation_version += 1
        row.reservation_updated_at = datetime.now(timezone.utc)
        await self.db.commit()
        return appointment_data(row)

    async def list(self, doctor_id, pregnancy_id, scope, page, page_size):
        pregnancy = await self.care.require_care(doctor_id, pregnancy_id)
        now = datetime.now(timezone.utc)
        base = [R.doctor_id == doctor_id, R.pregnancy_id == pregnancy_id]
        filters = {"upcoming": [R.reservation_status == "SCHEDULED", R.reservations_date >= now],
            "past": [R.reservation_status == "SCHEDULED", R.reservations_date < now],
            "cancelled": [R.reservation_status == "CANCELLED"]}
        counts = {}
        for key, conditions in filters.items():
            counts[key] = await self.db.scalar(select(func.count()).select_from(R).where(*base, *conditions))
        page = min(page, max(1, (counts[scope] + page_size - 1) // page_size))
        order = R.reservations_date.asc() if scope == "upcoming" else R.reservations_date.desc()
        rows = (await self.db.scalars(select(R).where(*base, *filters[scope]).order_by(order, R.id)
            .offset((page - 1) * page_size).limit(page_size))).all()
        return {"items": [appointment_data(row) for row in rows], "total": counts[scope],
            "page": page, "page_size": page_size, "counts": counts, "read_only": not pregnancy_active(pregnancy)}

    async def today(self, doctor_id, page=1, page_size=20):
        today = datetime.now(KST).date()
        start = datetime.combine(today, time.min, tzinfo=KST)
        care = select(Link.id).where(Link.doctor_id == doctor_id, Link.pregnancy_id == P.id,
            Link.preg_care_link_request_status == "APPROVED", Link.preg_care_link_status.is_(True),
            Link.preg_care_link_revoked_at.is_(None)).exists()
        base = select(R, User.user_name).join(P, R.pregnancy_id == P.id).join(User, P.user_id == User.id).where(
            R.doctor_id == doctor_id, R.reservation_status == "SCHEDULED", R.reservations_date >= start,
            R.reservations_date < start + timedelta(days=1), P.pregnancy_status == "PREBIRTH",
            P.pregnancy_ended_on.is_(None), User.user_status.is_(True), User.user_deleted_at.is_(None), care)
        total = await self.db.scalar(select(func.count()).select_from(base.subquery()))
        page = min(page, max(1, (total + page_size - 1) // page_size))
        rows = (await self.db.execute(
            base.order_by(R.reservations_date, R.id).offset((page - 1) * page_size).limit(page_size)
        )).all()
        return {"date": today.isoformat(), "total": total, "limit": page_size,
            "page": page, "page_size": page_size,
            "items": [appointment_data(row) | {"mother_name": name} for row, name in rows]}
