import logging
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import load_only
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException
from app.model.doctor_model import Doctor
from app.model.hospital_directory_model import HospitalDirectory
from app.model.doctor_verification_review_model import DoctorVerificationReview
from app.model.doctor_license_analysis_model import DoctorLicenseAnalysis
from app.service.doctor_license_storage import MAX_IMAGE_BYTES

logger = logging.getLogger(__name__)


class DoctorVerificationService:
    def __init__(self, db, storage, review_aid=None):
        self.db, self.storage, self.review_aid = db, storage, review_aid

    async def submit(self, identity, application, file, existing_id=None):
        hospital = await self.db.get(HospitalDirectory, application.hospital_directory_id,
            options=[load_only(HospitalDirectory.id, HospitalDirectory.hospital_name, HospitalDirectory.is_active)])
        if hospital is None or not hospital.is_active:
            raise HTTPException(422, "등록된 병원을 선택해 주세요.")
        if identity.doctor_email and application.doctor_email.casefold() != identity.doctor_email.casefold():
            raise HTTPException(422, "소셜 인증 이메일과 입력 이메일이 다릅니다.")
        # 저장할 때 메타데이터를 지우고 다시 압축하므로, 분석은 그 전에 업로드 원본으로 합니다.
        analysis = None
        if self.review_aid:
            raw = await file.read(MAX_IMAGE_BYTES + 1)
            await file.seek(0)
            analysis = await self.review_aid.analyze(raw)
        key = await self.storage.upload(file)
        committed = False
        try:
            if existing_id:
                doctor = (await self.db.execute(select(Doctor).where(Doctor.id == existing_id).with_for_update())).scalar_one()
                if doctor.doctor_review_status != "REJECTED":
                    raise HTTPException(409, "반려된 신청만 다시 제출할 수 있습니다.")
                doctor.doctor_submission_version += 1
            else:
                doctor = Doctor(doctor_provider=identity.doctor_provider, doctor_provider_id=identity.doctor_provider_id,
                    doctor_status=True, doctor_profession="의사", doctor_submission_version=1)
                self.db.add(doctor)
            doctor.doctor_name = application.doctor_name
            doctor.doctor_email = application.doctor_email
            doctor.doctor_phone = application.doctor_phone
            doctor.hospital_directory_id = hospital.id
            doctor.doctor_hospital = hospital.hospital_name
            doctor.doctor_license_number = application.doctor_license_number
            doctor.doctor_verification_file_key = key
            doctor.doctor_verification_status = False
            doctor.doctor_review_status = "PENDING"
            doctor.doctor_submitted_at = datetime.now(timezone.utc)
            doctor.doctor_reviewed_at = None
            doctor.doctor_rejection_reason = None
            await self.db.flush()
            await self.db.commit()
            committed = True
            if analysis:
                await self._save_analysis(doctor.id, doctor.doctor_submission_version, analysis)
            return doctor
        except IntegrityError:
            await self.db.rollback()
            raise HTTPException(409, "이미 가입된 의료진입니다. 다시 로그인해 주세요.") from None
        except Exception:
            await self.db.rollback()
            raise
        finally:
            if not committed:
                try:
                    await self.storage.delete(key)
                except Exception:
                    # 이미지·개인정보·서명 URL은 로그에 남기지 않습니다.
                    logger.error("면허증 제출 실패 후 미연결 파일 정리가 필요합니다.")

    async def _save_analysis(self, doctor_id, version, analysis):
        """접수가 끝난 뒤 별도로 저장합니다. 참고 결과 저장에 실패해도 접수는 유지합니다."""
        try:
            self.db.add(DoctorLicenseAnalysis(doctor_id=doctor_id, submission_version=version,
                level=analysis.level, result=analysis.model_dump(mode="json")))
            await self.db.commit()
        except Exception as error:
            logger.error("면허증 심사 보조 결과 저장 실패: %s", type(error).__name__)
            try:
                await self.db.rollback()
            except Exception:
                logger.error("면허증 심사 보조 결과 저장 취소 실패")

    async def review(self, doctor_id, decision, version, reason, reviewer):
        if decision == "REJECTED" and not reason:
            raise HTTPException(422, "반려 사유를 입력해 주세요.")
        doctor = (await self.db.execute(select(Doctor).where(Doctor.id == doctor_id).with_for_update())).scalar_one_or_none()
        if not doctor or not doctor.doctor_status or doctor.doctor_deleted_at:
            raise HTTPException(404, "검토할 의료진을 찾을 수 없습니다.")
        if doctor.doctor_review_status != "PENDING" or doctor.doctor_submission_version != version:
            raise HTTPException(409, "신청 상태가 변경됐습니다. 새로고침 후 확인해 주세요.")
        if not doctor.doctor_verification_file_key:
            raise HTTPException(409, "면허증 이미지가 없어 승인할 수 없습니다.")
        doctor.doctor_review_status = decision
        doctor.doctor_verification_status = decision == "APPROVED"
        doctor.doctor_reviewed_at = datetime.now(timezone.utc)
        doctor.doctor_rejection_reason = reason if decision == "REJECTED" else None
        self.db.add(DoctorVerificationReview(doctor_id=doctor.id, submission_version=version,
            decision=decision, reviewer=reviewer, reason=reason or None, file_key=doctor.doctor_verification_file_key))
        await self.db.commit()
        return doctor
