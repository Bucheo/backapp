from fastapi import Depends, HTTPException

from app.repository.pregnancy_repository import PregnancyRepository, get_pregnancy_repository
from app.schema.pregnancy_schema import PregnancyCreateDTO, PregnancyUpdateDTO, PregnancyVO
from app.schema.pregnancy_end_request_schema import PregnancyEndRequestVO
from app.schema.fetus_schema import FetusVO
from app.util.gestation_util import KST, exceeds_max_gestation

LMP_WEEKS_EXCEEDED_MESSAGE = "마지막 생리 시작일 기준 임신 주수가 43주 이상이면 등록·수정할 수 없습니다."


class PregnancyService:

    def __init__(self, repo: PregnancyRepository):
        self.repo = repo

    # 로그인한 사용자의 현재 임신 중(PREBIRTH) 정보 조회 (없으면 None)
    async def get_current_pregnancy(self, user_id: int) -> PregnancyVO | None:
        pregnancy = await self.repo.find_prebirth_by_user_id(user_id)
        if pregnancy is None:
            return None
        return PregnancyVO.model_validate(pregnancy, from_attributes=True)

    # 임신 정보 + 태아 정보 등록
    async def create_pregnancy(self, user_id: int, dto: PregnancyCreateDTO) -> dict:
        # 임신 중(PREBIRTH)인 정보가 이미 있으면 등록 불가 (수정만 가능)
        if await self.repo.exists_prebirth_by_user_id(user_id):
            raise HTTPException(status_code=409, detail="이미 등록된 임신 정보가 있습니다. 정보를 수정해 주세요.")

        # 마지막 생리 시작일로 계산한 주수가 43주 이상이면 등록할 수 없습니다.
        if exceeds_max_gestation(dto.pregnancy_gestational_reference):
            raise HTTPException(status_code=400, detail=LMP_WEEKS_EXCEEDED_MESSAGE)

        pregnancy = await self.repo.create_pregnancy_with_fetuses(user_id, dto)
        fetuses = await self.repo.find_fetuses_by_pregnancy_id(pregnancy.id)
        return {
            "pregnancy": PregnancyVO.model_validate(pregnancy, from_attributes=True),
            "fetuses": [FetusVO.model_validate(f, from_attributes=True) for f in fetuses],
        }

    # 임신 정보 + 태아 정보 수정 (+ 선택한 태아에 대한 임신 종료 신청)
    async def update_pregnancy(self, user_id: int, pregnancy_id: int, dto: PregnancyUpdateDTO) -> dict:
        # 본인 소유의 임신 정보만 수정할 수 있습니다.
        pregnancy = await self.repo.find_pregnancy_by_id_and_user_id(pregnancy_id, user_id)
        if pregnancy is None:
            raise HTTPException(status_code=404, detail="임신 정보를 찾을 수 없습니다.")

        # 이미 출산/종료된 임신은 수정할 수 없습니다.
        if pregnancy.pregnancy_status != "PREBIRTH" or pregnancy.pregnancy_ended_on is not None:
            raise HTTPException(status_code=409, detail="종료된 임신 정보는 수정할 수 없습니다.")

        # 기준일을 바꾸는 수정에서만 43주 이상을 막습니다. 기준일이 그대로인 수정(예: 종료 신청)은 막지 않습니다.
        reference_changed = (
            dto.pregnancy_gestational_reference.astimezone(KST).date()
            != pregnancy.pregnancy_gestational_reference.astimezone(KST).date()
        )
        if reference_changed and exceeds_max_gestation(dto.pregnancy_gestational_reference):
            raise HTTPException(status_code=400, detail=LMP_WEEKS_EXCEEDED_MESSAGE)

        fetuses = await self.repo.find_fetuses_by_pregnancy_id(pregnancy_id)
        existing_ids = {fetus.id for fetus in fetuses}
        requested_ids = [item.id for item in dto.fetuses if item.id is not None]

        # 이 임신에 속한 태아 id만 허용하고, 같은 id의 중복 전송도 막습니다.
        if len(requested_ids) != len(set(requested_ids)) or not set(requested_ids) <= existing_ids:
            raise HTTPException(status_code=400, detail="잘못된 태아 정보입니다.")

        # 종료 신청은 이미 등록된 태아에 대해서만 가능합니다.
        if any(item.end_requested and item.id is None for item in dto.fetuses):
            raise HTTPException(status_code=400, detail="등록되지 않은 태아에 대해서는 종료 신청을 할 수 없습니다.")

        # 이미 검토중이거나 수락된 종료 신청이 있는 태아는 다시 신청할 수 없습니다.
        end_requested_ids = [item.id for item in dto.fetuses if item.end_requested]
        if await self.repo.find_fetus_ids_with_open_end_request(end_requested_ids):
            raise HTTPException(status_code=409, detail="이미 종료 신청이 진행 중이거나 처리된 태아입니다.")

        # 검사 기록/종료 신청이 연결된 태아는 삭제할 수 없습니다.
        removed_ids = list(existing_ids - set(requested_ids))
        if await self.repo.find_fetus_ids_with_records(removed_ids):
            raise HTTPException(status_code=409, detail="기록이 있는 태아는 삭제할 수 없습니다.")

        end_requests = await self.repo.update_pregnancy_with_fetuses(pregnancy, dto, fetuses)
        fetuses = await self.repo.find_fetuses_by_pregnancy_id(pregnancy.id)
        return {
            "pregnancy": PregnancyVO.model_validate(pregnancy, from_attributes=True),
            "fetuses": [FetusVO.model_validate(f, from_attributes=True) for f in fetuses],
            "end_requests": [PregnancyEndRequestVO.model_validate(r, from_attributes=True) for r in end_requests],
        }

    # 임신 종료 신청 취소 (검토중일 때만 가능, 신청 정보는 삭제됩니다)
    async def cancel_end_request(self, user_id: int, pregnancy_id: int, end_request_id: int) -> None:
        # 본인 임신의 신청만 조회됩니다.
        end_request = await self.repo.find_end_request_by_id(pregnancy_id, end_request_id, user_id)
        if end_request is None:
            raise HTTPException(status_code=404, detail="종료 신청을 찾을 수 없습니다.")

        # 의사가 만든 요청 묶음(closure) 또는 이전 방식 기록은 산모 결정 API로만 처리합니다.
        if end_request.closure_id is not None or end_request.doctor_id is not None:
            raise HTTPException(status_code=409, detail="의료진이 요청한 종료는 이 방법으로 취소할 수 없습니다.")

        if end_request.preg_end_request_status != "CONSIDERING":
            raise HTTPException(status_code=409, detail="검토 중인 종료 신청만 취소할 수 있습니다.")

        await self.repo.delete_end_request(end_request)


# 레포지토리 주입 팩토리 함수
def get_pregnancy_service(repo: PregnancyRepository = Depends(get_pregnancy_repository)):
    return PregnancyService(repo)
