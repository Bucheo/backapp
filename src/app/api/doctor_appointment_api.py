from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.infrastructure.postgresql import get_postgresql_db
from app.api.doctor_patient_api import approved_doctor, response
from app.api.doctor_auth_api import check_origin
from app.schema.doctor_auth_schema import DoctorSessionDTO
from app.schema.doctor_appointment_schema import AppointmentScope, AppointmentCreate, AppointmentUpdate, AppointmentCancel
from app.service.doctor_appointment_service import DoctorAppointmentService

router = APIRouter()


@router.get("/appointments/today")
async def today(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50),
                doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    return response(await DoctorAppointmentService(db).today(doctor.id, page, page_size))


@router.get("/pregnancies/{pregnancy_id}/appointments")
async def appointments(pregnancy_id: int, scope: AppointmentScope = "upcoming", page: int = Query(1, ge=1),
                       page_size: int = Query(20, ge=1, le=50), doctor: DoctorSessionDTO = Depends(approved_doctor),
                       db: AsyncSession = Depends(get_postgresql_db)):
    return response(await DoctorAppointmentService(db).list(doctor.id, pregnancy_id, scope, page, page_size))


@router.post("/pregnancies/{pregnancy_id}/appointments")
async def create(pregnancy_id: int, values: AppointmentCreate, request: Request, background: BackgroundTasks,
                 doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    check_origin(request)
    return response(await DoctorAppointmentService(db).create(doctor.id, pregnancy_id, values, background))


@router.put("/pregnancies/{pregnancy_id}/appointments/{appointment_id}")
async def update(pregnancy_id: int, appointment_id: int, values: AppointmentUpdate, request: Request,
                 doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    check_origin(request)
    return response(await DoctorAppointmentService(db).change(doctor.id, pregnancy_id, appointment_id, values))


@router.post("/pregnancies/{pregnancy_id}/appointments/{appointment_id}/cancel")
async def cancel(pregnancy_id: int, appointment_id: int, values: AppointmentCancel, request: Request,
                 doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    check_origin(request)
    return response(await DoctorAppointmentService(db).change(doctor.id, pregnancy_id, appointment_id, values, cancel=True))
