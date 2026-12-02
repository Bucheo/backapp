"""면허증 분류 ViT의 학습·추론이 함께 쓰는 설정."""
from dataclasses import dataclass
from pathlib import Path

BASE_MODEL_NAME = "google/vit-base-patch16-224"
# 입력 크기별 사전학습 모델
BASE_MODELS = {224: BASE_MODEL_NAME, 384: "google/vit-base-patch16-384"}
# 학습 때 쓴 전처리를 가중치와 함께 저장하는 파일 이름
PREPROCESS_FILE = "license_preprocess.json"
# 순서가 모델 출력 번호입니다. 바꾸면 다시 학습해야 합니다.
LICENSE_LABELS = ("normal", "fake_document", "tampered_info", "replaced_face")
LICENSE_LABEL_NAMES = {
    "normal": "정상 의심",
    "fake_document": "문서 위조 의심",
    "tampered_info": "정보 변조 의심",
    "replaced_face": "사진 교체 의심",
    "undetermined": "판별 불가",
}
IMAGE_SIZE = 224
# 가장 높은 점수가 이보다 낮으면 판별 불가로 둡니다. 검증 데이터로 조정하지 않은 초기값입니다.
MIN_CONFIDENCE = 0.65
WEIGHT_DIR = Path(__file__).resolve().parents[1] / "weight" / "doctor_license_vit"


@dataclass(frozen=True)
class LicensePreprocess:
    """기본값은 전처리 파일이 없는 이전 가중치의 방식입니다."""
    image_size: int = IMAGE_SIZE
    rectify: bool = False
    normalize: bool = False
