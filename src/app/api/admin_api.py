from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.infrastructure.postgresql import get_postgresql_db
from app.model.doctor_model import Doctor
from app.model.doctor_verification_review_model import DoctorVerificationReview
from app.model.doctor_license_analysis_model import DoctorLicenseAnalysis
from app.schema.common_schema import ApiResponseDTO
from app.schema.doctor_verification_schema import AdminLoginDTO, DoctorReviewDTO
from app.service.admin_auth_service import (ADMIN_COOKIE, ADMIN_TTL, AdminAuthService, admin_key,
    admin_secure, check_admin_origin, get_admin_auth_service, require_admin)
from app.service.doctor_license_storage import DoctorLicenseStorage, get_doctor_license_storage
from app.service.doctor_verification_service import DoctorVerificationService

router = APIRouter()


def response(data=None, message="관리자 요청 완료"):
    result = JSONResponse(ApiResponseDTO(success=True, message=message, data=data).model_dump(mode="json"))
    result.headers["Cache-Control"] = "no-store"
    result.headers["Referrer-Policy"] = "no-referrer"
    return result


@router.post("/login")
async def login(values: AdminLoginDTO, request: Request, service: AdminAuthService = Depends(get_admin_auth_service)):
    check_admin_origin(request)
    token = await service.login(values.username, values.password, request.client.host if request.client else "unknown")
    result = response(message="관리자 로그인 완료")
    result.set_cookie(ADMIN_COOKIE, token, max_age=ADMIN_TTL, path="/admin", httponly=True, secure=admin_secure(), samesite="strict")
    return result


@router.get("/session")
async def session(username: str = Depends(require_admin)):
    return response({"username": username})


@router.post("/logout")
async def logout(request: Request, username: str = Depends(require_admin), service: AdminAuthService = Depends(get_admin_auth_service)):
    check_admin_origin(request)
    await service.redis.delete(admin_key(request.cookies[ADMIN_COOKIE]))
    result = response(message="관리자 로그아웃 완료")
    result.delete_cookie(ADMIN_COOKIE, path="/admin", httponly=True, secure=admin_secure(), samesite="strict")
    return result


def doctor_data(d):
    return {"id": d.id, "doctor_name": d.doctor_name, "doctor_email": d.doctor_email,
        "doctor_phone": d.doctor_phone, "doctor_hospital": d.doctor_hospital,
        "doctor_license_number": d.doctor_license_number, "verification_status": d.doctor_review_status,
        "submission_version": d.doctor_submission_version,
        "submitted_at": d.doctor_submitted_at.isoformat() if d.doctor_submitted_at else None,
        "reviewed_at": d.doctor_reviewed_at.isoformat() if d.doctor_reviewed_at else None,
        "rejection_reason": d.doctor_rejection_reason, "has_evidence": bool(d.doctor_verification_file_key)}


@router.get("/doctors")
async def doctors(status: Literal["PENDING", "APPROVED", "REJECTED"] = "PENDING", page: int = Query(default=1, ge=1),
                  username: str = Depends(require_admin), db: AsyncSession = Depends(get_postgresql_db)):
    conditions = (Doctor.doctor_review_status == status, Doctor.doctor_status.is_(True), Doctor.doctor_deleted_at.is_(None))
    count = await db.scalar(select(func.count()).select_from(Doctor).where(*conditions))
    rows = (await db.execute(select(Doctor).where(*conditions).order_by(Doctor.doctor_submitted_at.desc().nullslast(), Doctor.id.desc()).offset((page-1)*20).limit(20))).scalars().all()
    return response({"items": [doctor_data(d) for d in rows], "total": count, "page": page, "page_size": 20})


async def find_doctor(db, doctor_id):
    d = await db.get(Doctor, doctor_id)
    if d is None or not d.doctor_status or d.doctor_deleted_at:
        raise HTTPException(404, "의료진을 찾을 수 없습니다.")
    return d


@router.get("/doctors/{doctor_id}")
async def detail(doctor_id: int, username: str = Depends(require_admin), db: AsyncSession = Depends(get_postgresql_db)):
    d = await find_doctor(db, doctor_id)
    rows = (await db.execute(select(DoctorVerificationReview).where(DoctorVerificationReview.doctor_id == doctor_id).order_by(DoctorVerificationReview.id.desc()))).scalars().all()
    data = doctor_data(d)
    data["reviews"] = [{"decision": r.decision, "reviewer": r.reviewer, "reason": r.reason,
        "submission_version": r.submission_version, "reviewed_at": r.reviewed_at.isoformat()} for r in rows]
    # 이전 차수의 결과가 새 제출에 보이지 않도록 현재 차수만 조회합니다.
    analysis = await db.scalar(select(DoctorLicenseAnalysis).where(DoctorLicenseAnalysis.doctor_id == doctor_id,
        DoctorLicenseAnalysis.submission_version == d.doctor_submission_version)
        .order_by(DoctorLicenseAnalysis.id.desc()).limit(1))
    data["license_analysis"] = (analysis.result | {"analyzed_at": analysis.analyzed_at.isoformat()}) if analysis else None
    return response(data)


@router.get("/doctors/{doctor_id}/license-url")
async def license_url(doctor_id: int, username: str = Depends(require_admin), db: AsyncSession = Depends(get_postgresql_db),
                      storage: DoctorLicenseStorage = Depends(get_doctor_license_storage)):
    d = await find_doctor(db, doctor_id)
    return response({"url": await storage.view_url(d.doctor_verification_file_key), "expires_in": 120})


@router.post("/doctors/{doctor_id}/review")
async def review(doctor_id: int, values: DoctorReviewDTO, request: Request,
                 username: str = Depends(require_admin), db: AsyncSession = Depends(get_postgresql_db),
                 storage: DoctorLicenseStorage = Depends(get_doctor_license_storage)):
    check_admin_origin(request)
    d = await DoctorVerificationService(db, storage).review(doctor_id, values.decision, values.submission_version, values.reason, username)
    return response(doctor_data(d), "면허 검토 결과 저장 완료")
