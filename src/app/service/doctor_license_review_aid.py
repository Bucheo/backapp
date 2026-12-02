"""면허증 업로드 원본의 심사 보조 분석: 메타데이터 검사 후, 설정한 경우에만 ViT 분류.

ELA는 휴대폰 촬영본 평가에서 탐지하지 못해 제출 흐름에는 넣지 않습니다.
어떤 실패도 면허증 제출을 막지 않으며, 원본은 저장하거나 로그에 남기지 않습니다.
"""
import asyncio
import logging
import os
import threading
from pathlib import Path

from app.schema.doctor_license_analysis_schema import LicenseAnalysisDTO, LicenseModelCheckDTO, LicenseReviewAidDTO
from app.service.doctor_license_analyzer import ANALYZER_VERSION, analyze_license

logger = logging.getLogger(__name__)
BACKAPP_ROOT = Path(__file__).resolve().parents[3]
TIMEOUT_SECONDS = 30
_lock = threading.Lock()
_classifiers = {}


def load_classifier(weight_dir: Path):
    # torch·transformers는 모델을 설정한 서버에만 필요하므로 여기에서 불러옵니다.
    from app.service.doctor_license_classifier import DoctorLicenseClassifier

    return DoctorLicenseClassifier.load(weight_dir)


class DoctorLicenseReviewAid:
    def __init__(self, model_dir: str = "", loader=load_classifier, timeout=TIMEOUT_SECONDS):
        path = Path(model_dir.strip()) if model_dir.strip() else None
        self.model_dir = None if path is None else (path if path.is_absolute() else BACKAPP_ROOT / path)
        self.loader, self.timeout = loader, timeout

    def _classify(self, raw: bytes) -> LicenseModelCheckDTO:
        if self.model_dir is None:
            return LicenseModelCheckDTO(status="SKIPPED")
        version = self.model_dir.name
        try:
            # 모델은 한 번만 불러오며, GPU 메모리를 위해 한 번에 한 장씩 분류합니다. 실패는 캐시하지 않습니다.
            with _lock:
                if self.model_dir not in _classifiers:
                    _classifiers[self.model_dir] = self.loader(self.model_dir)
                result = _classifiers[self.model_dir].predict(raw)
            return LicenseModelCheckDTO(status="DONE", result=result, version=version)
        except Exception as error:
            # 오류 메시지에는 입력 내용이 포함될 수 있어 종류만 기록합니다.
            logger.error("면허증 분류 모델 실행 실패: %s", type(error).__name__)
            return LicenseModelCheckDTO(status="FAILED", version=version)

    def analyze_sync(self, raw: bytes) -> LicenseReviewAidDTO:
        metadata = analyze_license(raw, include_ela=False)
        model = self._classify(raw)
        label = model.result.label if model.result else None
        if metadata.reasons or label not in (None, "normal", "undetermined"):
            level = "REVIEW"
        elif metadata.level == "UNAVAILABLE" or model.status == "FAILED" or label == "undetermined":
            level = "UNAVAILABLE"
        else:
            level = "NO_SIGNAL"
        return LicenseReviewAidDTO(level=level, metadata=metadata, model=model)

    async def analyze(self, raw: bytes) -> LicenseReviewAidDTO:
        try:
            return await asyncio.wait_for(asyncio.to_thread(self.analyze_sync, raw), self.timeout)
        except Exception as error:
            logger.error("면허증 심사 보조 분석 실패: %s", type(error).__name__)
            status = "SKIPPED" if self.model_dir is None else "FAILED"
            return LicenseReviewAidDTO(level="UNAVAILABLE", model=LicenseModelCheckDTO(status=status),
                metadata=LicenseAnalysisDTO(level="UNAVAILABLE", stages={"metadata": "FAILED"},
                    analyzer_version=ANALYZER_VERSION))


def get_doctor_license_review_aid():
    return DoctorLicenseReviewAid(os.getenv("DOCTOR_LICENSE_MODEL_DIR", ""))
