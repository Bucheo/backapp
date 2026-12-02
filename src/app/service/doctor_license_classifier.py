"""미세조정한 ViT로 면허증 이미지를 분류하는 심사 보조 기능. 진위를 판정하지 않습니다.

CPU·GPU를 쓰는 동기 코드이므로 비동기 코드에서는 run_in_threadpool로 호출합니다.
transformers는 모델을 불러올 때만 필요하므로 서버의 필수 의존성이 아닙니다.
"""
import io
import json
import warnings
from pathlib import Path

import torch
from PIL import Image, ImageOps

from app.config.license_model import (LICENSE_LABEL_NAMES, LICENSE_LABELS, MIN_CONFIDENCE, PREPROCESS_FILE,
    WEIGHT_DIR, LicensePreprocess)
from app.schema.doctor_license_analysis_schema import LicenseClassificationDTO
from app.service.doctor_license_storage import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS
from app.util.image_transform_util import transform_image_license_vit
from app.util.license_image_util import prepare_license_image


def load_image(raw: bytes) -> Image.Image:
    """업로드 제한과 같은 조건으로 확인하고 EXIF 방향을 적용합니다. 실패하면 ValueError."""
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("이미지 크기를 확인해 주세요.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError("지원하지 않는 이미지입니다.")
                return ImageOps.exif_transpose(image).convert("RGB")
    except (OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("이미지를 읽지 못했습니다.") from None


class DoctorLicenseClassifier:
    def __init__(self, model, device="cpu", min_confidence=MIN_CONFIDENCE, preprocess=LicensePreprocess()):
        # 라벨 순서가 다른 가중치를 불러오면 결과가 뒤바뀌므로 시작할 때 막습니다.
        labels = tuple(model.config.id2label[index] for index in sorted(model.config.id2label))
        if labels != LICENSE_LABELS:
            raise ValueError("면허증 분류 모델의 라벨이 설정과 다릅니다.")
        self.model = model.to(device).eval()
        if model.config.image_size != preprocess.image_size:
            raise ValueError("면허증 분류 모델의 입력 크기가 전처리 설정과 다릅니다.")
        self.device, self.min_confidence, self.preprocess = device, min_confidence, preprocess

    @classmethod
    def load(cls, weight_dir: Path = WEIGHT_DIR, device: str | None = None):
        if not (Path(weight_dir) / "config.json").is_file():
            raise FileNotFoundError(f"학습한 가중치가 없습니다: {weight_dir}")
        from transformers import AutoModelForImageClassification

        # safetensors만 읽어 가중치 파일의 임의 코드 실행을 막습니다.
        model = AutoModelForImageClassification.from_pretrained(weight_dir, local_files_only=True, use_safetensors=True)
        settings = Path(weight_dir) / PREPROCESS_FILE
        preprocess = (LicensePreprocess(**json.loads(settings.read_text(encoding="utf-8")))
            if settings.is_file() else LicensePreprocess())
        return cls(model, device or ("cuda" if torch.cuda.is_available() else "cpu"), preprocess=preprocess)

    def predict(self, raw: bytes) -> LicenseClassificationDTO:
        image = prepare_license_image(load_image(raw), self.preprocess.rectify, self.preprocess.normalize)
        pixels = transform_image_license_vit(image, self.preprocess.image_size).unsqueeze(0).to(self.device)
        with torch.inference_mode():
            values = self.model(pixel_values=pixels).logits.softmax(dim=-1)[0].tolist()
        scores = dict(zip(LICENSE_LABELS, values, strict=True))
        best = max(scores, key=scores.get)
        label = best if scores[best] >= self.min_confidence else "undetermined"
        return LicenseClassificationDTO(label=label, label_name=LICENSE_LABEL_NAMES[label], scores=scores)
