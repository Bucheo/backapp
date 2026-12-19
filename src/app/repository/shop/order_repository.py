from datetime import datetime

from fastapi import Depends
from sqlalchemy import delete, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config.shop.shop_config import KST, TEST_COUPON_NAME
from app.enum.babyshop_enum import PaymentStatusEnum
from app.infrastructure.postgresql import get_postgresql_db
from app.model.product_model import Product
from app.model.shop.address_model import ShippingAddress
from app.model.shop.cart_model import CartItem
from app.model.shop.coupon_model import Coupon, UserCoupon
from app.model.shop.order_model import ShopOrder, ShopOrderItem
from app.model.shop.return_model import ReturnRequest
from app.model.shop.review_model import ShopReview


class OrderRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # 1. 주문
    async def find_visible_products(self, product_ids: set[int]) -> list[Product]:
        return list((await self.db.scalars(
            select(Product).where(Product.id.in_(product_ids), Product.product_is_visible.is_(True))
        )).all())

    # 내 쿠폰: (회원 쿠폰, 쿠폰 종류)
    async def find_user_coupon(self, user_id: int, user_coupon_id: int):
        return (await self.db.execute(
            select(UserCoupon, Coupon)
            .join(Coupon, Coupon.id == UserCoupon.coupon_id)
            .where(UserCoupon.id == user_coupon_id, UserCoupon.user_id == user_id)
        )).first()

    async def add_order(self, order: ShopOrder):
        self.db.add(order)
        await self.db.commit()

    # 결제 완료·환불 주문과 결제 대기 주문을 내역에 보여 준다. (지금은 테스트 결제라 주문이 결제 대기로 남는다. 결제 실패는 제외)
    async def find_orders(self, user_id: int) -> list[ShopOrder]:
        return list((await self.db.scalars(
            select(ShopOrder).options(selectinload(ShopOrder.items))
            .where(
                ShopOrder.user_id == user_id,
                ShopOrder.payment_status != PaymentStatusEnum.FAILED.value,
            )
            .order_by(ShopOrder.id.desc())
        )).all())

    async def find_order(self, user_id: int, order_id: int) -> ShopOrder | None:
        return await self.db.scalar(
            select(ShopOrder).options(selectinload(ShopOrder.items)).where(ShopOrder.id == order_id, ShopOrder.user_id == user_id)
        )

    # lock=True 이면 결제 승인 중에 같은 주문을 다른 요청이 바꾸지 못하게 잠근다.
    async def find_order_by_number(self, user_id: int, order_number: str, lock: bool = False) -> ShopOrder | None:
        query = select(ShopOrder).options(selectinload(ShopOrder.items)).where(
            ShopOrder.order_number == order_number, ShopOrder.user_id == user_id
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self.db.scalar(query)

    # 이미 리뷰를 쓴 주문 상품 id
    async def find_reviewed_item_ids(self, item_ids: list[int]) -> set[int]:
        if not item_ids:
            return set()
        return set((await self.db.scalars(select(ShopReview.order_item_id).where(ShopReview.order_item_id.in_(item_ids)))).all())

    # 아래 두 함수는 커밋하지 않는다. 주문 변경과 함께 commit() 으로 한 번에 저장한다.
    # 쿠폰 사용 처리(used=True) 또는 주문 취소로 인한 되돌리기(used=False)
    async def set_coupon_used(self, user_coupon_id: int, used: bool):
        # 확인용 쿠폰은 사용 처리하지 않아 계속 다시 쓸 수 있다.
        test_coupon_ids = select(Coupon.id).where(Coupon.coupon_name == TEST_COUPON_NAME)
        await self.db.execute(
            update(UserCoupon)
            .where(UserCoupon.id == user_coupon_id, UserCoupon.coupon_id.not_in(test_coupon_ids))
            .values(user_coupon_used_at=datetime.now(KST) if used else None)
        )

    async def delete_ordered_cart_items(self, user_id: int, items: list[ShopOrderItem]):
        pairs = [(item.product_id, item.item_option) for item in items]
        await self.db.execute(
            delete(CartItem).where(CartItem.user_id == user_id, tuple_(CartItem.product_id, CartItem.cart_option).in_(pairs))
        )

    async def commit(self):
        await self.db.commit()

    # 2. 교환·반품
    async def find_return(self, order_id: int) -> ReturnRequest | None:
        return await self.db.scalar(select(ReturnRequest).where(ReturnRequest.order_id == order_id))

    async def add_return(self, request: ReturnRequest):
        self.db.add(request)
        await self.db.commit()

    # 3. 배송지
    async def find_addresses(self, user_id: int) -> list[ShippingAddress]:
        return list((await self.db.scalars(
            select(ShippingAddress).where(ShippingAddress.user_id == user_id)
            .order_by(ShippingAddress.is_default.desc(), ShippingAddress.id.desc())
        )).all())

    async def find_address(self, user_id: int, address_id: int) -> ShippingAddress | None:
        return await self.db.scalar(
            select(ShippingAddress).where(ShippingAddress.id == address_id, ShippingAddress.user_id == user_id)
        )

    # 기본 배송지는 하나만 두기 위해 새로 지정하기 전에 기존 기본 배송지를 해제한다. (커밋은 add_address·commit 에서)
    async def clear_default_addresses(self, user_id: int):
        await self.db.execute(
            update(ShippingAddress).where(ShippingAddress.user_id == user_id, ShippingAddress.is_default.is_(True)).values(is_default=False)
        )

    async def add_address(self, address: ShippingAddress):
        self.db.add(address)
        await self.db.commit()

    async def delete_address(self, address: ShippingAddress):
        await self.db.delete(address)
        await self.db.commit()


def get_order_repository(db: AsyncSession = Depends(get_postgresql_db)):
    return OrderRepository(db)
