from datetime import datetime, timezone
from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Identity, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.infrastructure.postgresql import Base


class DoctorLicenseAnalysis(Base):
    """제출 원본을 분석한 참고 결과. 이미지와 파일에서 읽은 문자열은 저장하지 않습니다."""
    __tablename__ = "doctor_license_analyses"
    __table_args__ = (Index("ix_doctor_license_analyses_submission", "doctor_id", "submission_version"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    doctor_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("doctors.id"), nullable=False)
    submission_version: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
        default=lambda: datetime.now(timezone.utc))
