from datetime import date

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.dependency.auth_dependency import get_current_user
from app.schema.calender_schema import (
    CalenderDayResponseDTO, CalenderMonthResponseDTO, CalenderScheduleCreateDTO, CalenderScheduleResponseDTO,
    CalenderScheduleUpdateDTO,
)
from app.schema.common_schema import ApiResponseDTO
from app.schema.user_schema import UserClaimDTO
from app.service.calender_service import CalenderService, get_calender_service

# main.py에서 prefix="/pregnancies"로 등록합니다. 캘린더는 임신 정보(pregnancy_id)에 속합니다.
router = APIRouter()


# 월별 조회: 일정 목록 + 진료 기록/증상 일지가 있는 날짜 (달력에 표시용)
@router.get("/{pregnancy_id}/calenders", response_model=ApiResponseDTO[CalenderMonthResponseDTO])
async def get_calender_month(
    response: Response,
    pregnancy_id: int = Path(gt=0),
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    claims: UserClaimDTO = Depends(get_current_user),
    service: CalenderService = Depends(get_calender_service),
):
    response.headers["Cache-Control"] = "no-store"
    result = await service.get_month(claims.id, pregnancy_id, year, month)
    return ApiResponseDTO(success=True, message="월별 캘린더 조회 성공", data=result)


# 날짜별 상세: 해당 날짜의 일정 + 진료 기록 + 증상 일지 (진료 기록/증상 일지는 읽기 전용)
@router.get("/{pregnancy_id}/calenders/day", response_model=ApiResponseDTO[CalenderDayResponseDTO])
async def get_calender_day(
    response: Response,
    pregnancy_id: int = Path(gt=0),
    target_date: date = Query(alias="date", description="조회할 날짜 (YYYY-MM-DD, 한국 시간 기준)"),
    claims: UserClaimDTO = Depends(get_current_user),
    service: CalenderService = Depends(get_calender_service),
):
    response.headers["Cache-Control"] = "no-store"
    result = await service.get_day(claims.id, pregnancy_id, target_date)
    return ApiResponseDTO(success=True, message="날짜별 캘린더 조회 성공", data=result)


@router.post(
    "/{pregnancy_id}/calenders/schedules",
    response_model=ApiResponseDTO[CalenderScheduleResponseDTO],
    status_code=status.HTTP_201_CREATED,
)
async def create_calender_schedule(
    dto: CalenderScheduleCreateDTO,
    pregnancy_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: CalenderService = Depends(get_calender_service),
):
    # pregnancy_id 소유권은 검증된 토큰의 ID로 확인합니다.
    result = await service.create(claims.id, pregnancy_id, dto)
    return ApiResponseDTO(success=True, message="일정 등록 성공", data=result)


@router.patch("/{pregnancy_id}/calenders/schedules/{schedule_id}", response_model=ApiResponseDTO[CalenderScheduleResponseDTO])
async def update_calender_schedule(
    dto: CalenderScheduleUpdateDTO,
    pregnancy_id: int = Path(gt=0),
    schedule_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: CalenderService = Depends(get_calender_service),
):
    result = await service.update(claims.id, pregnancy_id, schedule_id, dto)
    return ApiResponseDTO(success=True, message="일정 수정 성공", data=result)


@router.delete("/{pregnancy_id}/calenders/schedules/{schedule_id}", response_model=ApiResponseDTO)
async def delete_calender_schedule(
    pregnancy_id: int = Path(gt=0),
    schedule_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: CalenderService = Depends(get_calender_service),
):
    await service.delete(claims.id, pregnancy_id, schedule_id)
    return ApiResponseDTO(success=True, message="일정 삭제 성공")
