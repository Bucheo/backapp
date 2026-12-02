from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

AnalysisStage = Literal["metadata", "ela"]


class LicenseAnalysisReasonDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    stage: AnalysisStage
    code: Literal["EDITING_SOFTWARE", "GENERATIVE_AI", "MODIFIED_AFTER_CAPTURE", "ELA_REGION"]
    message: str
    # [x, y, 너비, 높이]. EXIF 방향을 적용한, 관리자가 보는 이미지 기준 좌표입니다.
    box: tuple[int, int, int, int] | None = None


class LicenseClassificationDTO(BaseModel):
    """ViT 분류 결과. 점수는 softmax 값이며 위조 확률이나 검증된 정확도가 아닙니다."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    label: Literal["normal", "fake_document", "tampered_info", "replaced_face", "undetermined"]
    label_name: str
    scores: dict[str, float]


class LicenseAnalysisDTO(BaseModel):
    """관리자 심사 참고 정보. NO_SIGNAL은 진본이라는 뜻이 아닙니다."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    level: Literal["REVIEW", "NO_SIGNAL", "UNAVAILABLE"]
    reasons: list[LicenseAnalysisReasonDTO] = Field(default_factory=list)
    stages: dict[AnalysisStage, Literal["DONE", "SKIPPED", "FAILED"]]
    analyzer_version: str


class LicenseModelCheckDTO(BaseModel):
    """SKIPPED는 모델을 설정하지 않은 상태입니다."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    status: Literal["DONE", "SKIPPED", "FAILED"]
    result: LicenseClassificationDTO | None = None
    version: str | None = None


class LicenseReviewAidDTO(BaseModel):
    """관리자 화면에 보여 줄 참고 정보. 어떤 값도 승인·반려를 결정하지 않습니다."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    level: Literal["REVIEW", "NO_SIGNAL", "UNAVAILABLE"]
    metadata: LicenseAnalysisDTO
    model: LicenseModelCheckDTO
