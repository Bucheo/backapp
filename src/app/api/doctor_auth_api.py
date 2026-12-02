from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, HTTPException, Request, Form, File, UploadFile, Query
from pydantic import ValidationError
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.infrastructure.postgresql import get_postgresql_db
from app.model.hospital_directory_model import HospitalDirectory
from app.schema.doctor_verification_schema import DoctorApplicationDTO
from app.service.doctor_license_storage import DoctorLicenseStorage, get_doctor_license_storage
from app.service.doctor_verification_service import DoctorVerificationService
from app.service.doctor_license_review_aid import DoctorLicenseReviewAid, get_doctor_license_review_aid
from fastapi.responses import JSONResponse, RedirectResponse
from app.schema.common_schema import ApiResponseDTO
from app.schema.doctor_auth_schema import DoctorProviderName, DoctorSessionDTO, DoctorSocialIdentityDTO
from app.service.doctor_auth_service import (
    AUTH_PATH, FLOW_TTL, PENDING_TTL, SESSION_TTL, SESSION_COOKIE, PENDING_COOKIE,
    DoctorAuthService, get_doctor_auth_service, frontend_url, secure_cookies,
)

router = APIRouter()


def set_cookie(response, name: str, token: str, max_age: int, path: str = AUTH_PATH):
    response.set_cookie(name, token, max_age=max_age, path=path,
                        httponly=True, secure=secure_cookies(), samesite="lax")


def clear_cookie(response, name: str, path: str = AUTH_PATH):
    response.delete_cookie(name, path=path, httponly=True, secure=secure_cookies(), samesite="lax")


def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def check_origin(request: Request):
    parts = urlsplit(frontend_url())
    if request.headers.get("origin") != f"{parts.scheme}://{parts.netloc}":
        raise HTTPException(403, "허용되지 않은 요청입니다.")


async def application_identity(request, service):
    """첫 가입은 OAuth 임시 세션, 재제출은 반려된 본인 세션만 허용합니다."""
    if request.cookies.get(PENDING_COOKIE):
        return await service.pending(request.cookies.get(PENDING_COOKIE)), None
    profile = await service.session(request.cookies.get(SESSION_COOKIE))
    if profile.verification_status != "REJECTED":
        raise HTTPException(403, "새 가입 또는 반려된 신청만 제출할 수 있습니다.")
    doctor = await service.doctors.find_by_id(profile.id)
    return DoctorSocialIdentityDTO(doctor_provider=doctor.doctor_provider,
        doctor_provider_id=doctor.doctor_provider_id, doctor_email=doctor.doctor_email), doctor.id


@router.get("/application")
async def application(request: Request, service: DoctorAuthService = Depends(get_doctor_auth_service)):
    identity, existing_id = await application_identity(request, service)
    profile = await service.session(request.cookies.get(SESSION_COOKIE)) if existing_id else None
    data = {"identity": identity.model_dump(), "profile": profile.model_dump() if profile else None}
    return no_store(JSONResponse(ApiResponseDTO(success=True, message="가입 입력 정보", data=data).model_dump(mode="json")))


@router.get("/hospitals")
async def hospitals(request: Request, query: str = Query(default="", max_length=100),
                    service: DoctorAuthService = Depends(get_doctor_auth_service),
                    db: AsyncSession = Depends(get_postgresql_db)):
    await application_identity(request, service)
    if not query.strip():
        return no_store(JSONResponse(ApiResponseDTO(success=True, message="병원명 또는 주소를 입력해 주세요.", data=[]).model_dump()))
    q = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    statement = select(HospitalDirectory.id, HospitalDirectory.hospital_name, HospitalDirectory.hospital_address,
        HospitalDirectory.obgyn_specialist_count).where(HospitalDirectory.is_active).order_by(
        HospitalDirectory.hospital_name, HospitalDirectory.hospital_address, HospitalDirectory.id).limit(30)
    statement = statement.where(or_(HospitalDirectory.hospital_name.ilike(f"%{q}%", escape="\\"), HospitalDirectory.hospital_address.ilike(f"%{q}%", escape="\\")))
    rows = (await db.execute(statement)).all()
    data = [{"id": h.id, "hospital_name": h.hospital_name, "hospital_address": h.hospital_address,
        "obgyn_specialist_count": h.obgyn_specialist_count} for h in rows]
    return no_store(JSONResponse(ApiResponseDTO(success=True, message="병원 검색", data=data).model_dump()))


@router.post("/apply")
async def apply(request: Request, application: str = Form(max_length=8000), file: UploadFile = File(),
                service: DoctorAuthService = Depends(get_doctor_auth_service),
                storage: DoctorLicenseStorage = Depends(get_doctor_license_storage),
                db: AsyncSession = Depends(get_postgresql_db),
                review_aid: DoctorLicenseReviewAid = Depends(get_doctor_license_review_aid)):
    check_origin(request)
    identity, existing_id = await application_identity(request, service)
    try:
        values = DoctorApplicationDTO.model_validate_json(application)
    except ValidationError:
        raise HTTPException(422, "필수 입력값과 확인 항목을 다시 확인해 주세요.") from None
    await DoctorVerificationService(db, storage, review_aid).submit(identity, values, file, existing_id)
    _, token, _ = await service.finish(identity)
    await service.clear("pending", request.cookies.get(PENDING_COOKIE))
    await service.clear("session", request.cookies.get(SESSION_COOKIE))
    response = JSONResponse(ApiResponseDTO(success=True, message="의료진 가입 및 면허 검토 접수 완료").model_dump())
    clear_cookie(response, PENDING_COOKIE)
    set_cookie(response, SESSION_COOKIE, token, SESSION_TTL)
    return no_store(response)


@router.get("/session", response_model=ApiResponseDTO[DoctorSessionDTO])
async def session(request: Request, service: DoctorAuthService = Depends(get_doctor_auth_service)):
    profile = await service.session(request.cookies.get(SESSION_COOKIE))
    return no_store(JSONResponse(ApiResponseDTO(success=True, message="의료진 로그인 확인", data=profile).model_dump(mode="json")))


@router.get("/pending", response_model=ApiResponseDTO[DoctorSocialIdentityDTO])
async def pending(request: Request, service: DoctorAuthService = Depends(get_doctor_auth_service)):
    identity = await service.pending(request.cookies.get(PENDING_COOKIE))
    return no_store(JSONResponse(ApiResponseDTO(success=True, message="의료진 소셜 인증 확인", data=identity).model_dump(mode="json")))


@router.post("/pending/cancel")
async def cancel_pending(request: Request, service: DoctorAuthService = Depends(get_doctor_auth_service)):
    check_origin(request)
    await service.clear("pending", request.cookies.get(PENDING_COOKIE))
    response = JSONResponse(ApiResponseDTO(success=True, message="추가정보 입력 취소").model_dump(mode="json"))
    clear_cookie(response, PENDING_COOKIE)
    return no_store(response)


@router.post("/logout")
async def logout(request: Request, service: DoctorAuthService = Depends(get_doctor_auth_service)):
    check_origin(request)
    await service.clear("session", request.cookies.get(SESSION_COOKIE))
    response = JSONResponse(ApiResponseDTO(success=True, message="의료진 로그아웃").model_dump(mode="json"))
    clear_cookie(response, SESSION_COOKIE)
    return no_store(response)


@router.get("/{provider}")
async def login(provider: DoctorProviderName, service: DoctorAuthService = Depends(get_doctor_auth_service)):
    url, state = await service.begin(provider)
    response = RedirectResponse(url, status_code=302)
    set_cookie(response, f"doctor_oauth_state_{provider}", state, FLOW_TTL, f"{AUTH_PATH}/{provider}")
    return no_store(response)


@router.get("/{provider}/callback")
async def callback(provider: DoctorProviderName, request: Request, code: str | None = None,
                   state: str | None = None, error: str | None = None,
                   service: DoctorAuthService = Depends(get_doctor_auth_service)):
    cookie_name = f"doctor_oauth_state_{provider}"
    try:
        await service.validate_state(provider, state, request.cookies.get(cookie_name))
        if error or not code:
            response = RedirectResponse(f"{frontend_url()}/login?error=cancelled", status_code=302)
        else:
            identity = await service.exchange(provider, code, state)
            kind, token, route = await service.finish(identity)
            response = RedirectResponse(frontend_url() + route, status_code=302)
            # 새 인증으로 로그인 대상이 바뀌면 이전 계정 세션/임시정보는 폐기합니다.
            await service.clear("pending", request.cookies.get(PENDING_COOKIE))
            await service.clear("session", request.cookies.get(SESSION_COOKIE))
            clear_cookie(response, SESSION_COOKIE)
            clear_cookie(response, PENDING_COOKIE)
            if kind == "pending":
                set_cookie(response, PENDING_COOKIE, token, PENDING_TTL)
            else:
                set_cookie(response, SESSION_COOKIE, token, SESSION_TTL)
    except HTTPException as exc:
        error_code = "account_disabled" if exc.status_code == 403 else "login_failed"
        response = RedirectResponse(f"{frontend_url()}/login?error={error_code}", status_code=302)
    clear_cookie(response, cookie_name, f"{AUTH_PATH}/{provider}")
    return no_store(response)
