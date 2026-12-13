import json
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.infrastructure.postgresql import get_postgresql_db
from app.api.doctor_patient_api import approved_doctor, response
from app.api.doctor_auth_api import check_origin
from app.schema.doctor_auth_schema import DoctorSessionDTO
from app.schema.doctor_record_schema import DoctorRecordCreateDTO, DoctorRecordCorrectionDTO, RiskKind, RiskReviewUpdateDTO
from app.service.doctor_record_service import DoctorRecordService
from app.config.risk_features import FEATURES, FEATURE_SCHEMA_VERSION
from app.service.preterm_triage_service import PretermTriageService
from app.service.preterm_prediction_service import attach_predictions, needs_legacy_prediction

router = APIRouter()


@router.get("/recent-records")
async def recent_records(page: int = Query(1, ge=1), page_size: int = Query(5, ge=1, le=50),
                         doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    return response(await DoctorRecordService(db).recent_records(doctor.id, page, page_size))


@router.get("/feature-schema")
async def feature_schema(doctor: DoctorSessionDTO = Depends(approved_doctor)):
    return response({"version": FEATURE_SCHEMA_VERSION, "provisional": False, "features": FEATURES})


@router.get("/pregnancies/{pregnancy_id}/exam-baseline")
async def exam_baseline(pregnancy_id: int, doctor: DoctorSessionDTO = Depends(approved_doctor),
                        db: AsyncSession = Depends(get_postgresql_db)):
    return response(await DoctorRecordService(db).exam_baseline(doctor.id, pregnancy_id))


@router.get("/model-report")
async def model_report(doctor: DoctorSessionDTO = Depends(approved_doctor)):
    """학습 스크립트가 만든 집계 결과입니다. 파일이 없으면 null을 돌려줍니다."""
    path = Path(__file__).parents[1] / "config" / "model_report.json"
    return response(json.loads(path.read_text(encoding="utf-8")) if path.exists() else None)


@router.get("/pregnancies/{pregnancy_id}/preterm-triage")
async def preterm_triage(pregnancy_id: int, doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    return response(await PretermTriageService(db).assess(doctor.id, pregnancy_id))


@router.get("/pregnancies/{pregnancy_id}/records")
async def records(pregnancy_id: int, page: int | None = Query(None, ge=1),
                  page_size: int = Query(10, ge=1, le=50), record_id: int | None = Query(None, ge=1),
                  doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    service = DoctorRecordService(db)
    data = await service.records(doctor.id, pregnancy_id, page, page_size, record_id)
    if any(needs_legacy_prediction(record) for record in data["records"]):
        pregnancy = await service.require_care(doctor.id, pregnancy_id)
        await attach_predictions(db, pregnancy, data["records"])
    return response(data)


@router.post("/pregnancies/{pregnancy_id}/records")
async def create_record(pregnancy_id: int, values: DoctorRecordCreateDTO, request: Request, background: BackgroundTasks,
                        doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    check_origin(request)
    return response(await DoctorRecordService(db).create(doctor.id, pregnancy_id, values, background))


@router.put("/pregnancies/{pregnancy_id}/records/{record_id}/reviews/{kind}")
async def save_review(pregnancy_id: int, record_id: int, kind: RiskKind, values: RiskReviewUpdateDTO, request: Request,
                      doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    check_origin(request)
    return response(await DoctorRecordService(db).save_review(doctor.id, pregnancy_id, record_id, kind, values))


@router.get("/pregnancies/{pregnancy_id}/records/{record_id}")
async def detail(pregnancy_id: int, record_id: int, doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    return response(await DoctorRecordService(db).detail(doctor.id, pregnancy_id, record_id))


@router.post("/pregnancies/{pregnancy_id}/records/{record_id}/corrections")
async def correct(pregnancy_id: int, record_id: int, values: DoctorRecordCorrectionDTO, request: Request,
                  doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    check_origin(request)
    return response(await DoctorRecordService(db).correct(doctor.id, pregnancy_id, record_id, values))


@router.post("/pregnancies/{pregnancy_id}/records/{record_id}/predictions")
async def recalculate(pregnancy_id: int, record_id: int, request: Request,
                      doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    check_origin(request)
    return response(await DoctorRecordService(db).recalculate(doctor.id, pregnancy_id, record_id))


@router.get("/pregnancies/{pregnancy_id}/records/{record_id}/history")
async def history(pregnancy_id: int, record_id: int, page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=20),
                  doctor: DoctorSessionDTO = Depends(approved_doctor), db: AsyncSession = Depends(get_postgresql_db)):
    return response(await DoctorRecordService(db).history(doctor.id, pregnancy_id, record_id, page, page_size))
