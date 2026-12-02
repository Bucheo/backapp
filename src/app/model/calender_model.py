from datetime import datetime
from sqlalchemy import BigInteger, Text, Boolean, DateTime, Identity, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

# PostgreSQL의 Base를 상속받아서 서버가 켜질 때 동기화시킨다.
from app.infrastructure.postgresql import Base
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.model.pregnancy_model import Pregnancy


class Calender(Base):
    __tablename__ = "calenders"  # 캘린더 (임신 정보별 날짜 하루 = 한 행, 한국 시간 0시 기준)
    __table_args__ = (UniqueConstraint("pregnancy_id", "calender_date", name="uq_calender_pregnancy_date"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)  # 기본키 (PK)
    calender_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # 날짜

    # 관계
    pregnancy_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("pregnancies.id"), nullable=False)  # 외래키 (FK)
    pregnancy: Mapped["Pregnancy"] = relationship("Pregnancy", back_populates="calenders")
    schedules: Mapped[list["CalenderSchedule"]] = relationship(
        "CalenderSchedule", back_populates="calender", cascade="all, delete-orphan")


class CalenderSchedule(Base):
    __tablename__ = "calender_schedules"  # 캘린더 일정

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)  # 기본키 (PK)
    calender_schedule_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # 시간
    calender_schedule_title: Mapped[str] = mapped_column(Text, nullable=False)  # 제목
    calender_schedule_memo: Mapped[str | None] = mapped_column(Text)  # 메모
    calender_place: Mapped[str | None] = mapped_column(Text)  # 일정 장소
    calender_push: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")  # 알림 받기 여부

    # 관계
    calender_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("calenders.id"), nullable=False)  # 외래키 (FK)
    calender: Mapped["Calender"] = relationship("Calender", back_populates="schedules")
