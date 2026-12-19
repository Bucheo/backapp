from fastapi import APIRouter, Depends, Path, status

from app.dependency.auth_dependency import get_current_user
from app.schema.common_schema import ApiResponseDTO
from app.schema.shop.order_schema import (
    AddressCreateDTO, AddressDTO, AddressUpdateDTO, OrderCreateDTO, OrderDTO, ReturnCreateDTO, ReturnDTO,
)
from app.schema.user_schema import UserClaimDTO
from app.service.shop.order_service import OrderService, get_order_service

router = APIRouter()


# 1. 주문 (생성하면 결제 대기 상태이고, 이 상태로도 주문 내역에 나옵니다.)
@router.post("/orders", response_model=ApiResponseDTO[OrderDTO], status_code=status.HTTP_201_CREATED)
async def create_order(
    dto: OrderCreateDTO,
    claims: UserClaimDTO = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    result = await service.create(claims.id, dto)
    return ApiResponseDTO(success=True, message="주문 생성 성공", data=result)


@router.get("/orders", response_model=ApiResponseDTO[list[OrderDTO]])
async def get_orders(claims: UserClaimDTO = Depends(get_current_user), service: OrderService = Depends(get_order_service)):
    result = await service.get_orders(claims.id)
    return ApiResponseDTO(success=True, message="주문 내역 조회 성공", data=result)


@router.get("/orders/{order_id}", response_model=ApiResponseDTO[OrderDTO])
async def get_order(
    order_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    result = await service.get_order(claims.id, order_id)
    return ApiResponseDTO(success=True, message="주문 상세 조회 성공", data=result)


@router.post("/orders/{order_id}/cancel", response_model=ApiResponseDTO[OrderDTO])
async def cancel_order(
    order_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    result = await service.cancel(claims.id, order_id)
    return ApiResponseDTO(success=True, message="주문 취소 성공", data=result)


@router.post("/orders/{order_id}/returns", response_model=ApiResponseDTO[ReturnDTO], status_code=status.HTTP_201_CREATED)
async def create_return(
    dto: ReturnCreateDTO,
    order_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    result = await service.create_return(claims.id, order_id, dto)
    return ApiResponseDTO(success=True, message="교환·반품 신청 성공", data=result)


# 2. 배송지
@router.get("/addresses", response_model=ApiResponseDTO[list[AddressDTO]])
async def get_addresses(claims: UserClaimDTO = Depends(get_current_user), service: OrderService = Depends(get_order_service)):
    result = await service.get_addresses(claims.id)
    return ApiResponseDTO(success=True, message="배송지 조회 성공", data=result)


@router.post("/addresses", response_model=ApiResponseDTO[AddressDTO], status_code=status.HTTP_201_CREATED)
async def create_address(
    dto: AddressCreateDTO,
    claims: UserClaimDTO = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    result = await service.create_address(claims.id, dto)
    return ApiResponseDTO(success=True, message="배송지 등록 성공", data=result)


@router.patch("/addresses/{address_id}", response_model=ApiResponseDTO[AddressDTO])
async def update_address(
    dto: AddressUpdateDTO,
    address_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    result = await service.update_address(claims.id, address_id, dto)
    return ApiResponseDTO(success=True, message="배송지 수정 성공", data=result)


@router.delete("/addresses/{address_id}", response_model=ApiResponseDTO[None])
async def delete_address(
    address_id: int = Path(gt=0),
    claims: UserClaimDTO = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    await service.delete_address(claims.id, address_id)
    return ApiResponseDTO(success=True, message="배송지 삭제 성공")
