"""면허증 분류 데이터셋(DATA/<분할>/<라벨>/*.jpg)과 평가 지표."""
import hashlib
import os
from pathlib import Path

from PIL import Image
from torch.utils.data import Dataset
from torchvision import transforms

from app.config.license_model import LICENSE_LABELS, LicensePreprocess
from app.util import license_image_util
from app.util.image_transform_util import transform_image_license_vit

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


class LicenseDataset(Dataset):
    def __init__(self, split_dir: Path, preprocess: LicensePreprocess = LicensePreprocess(), augment=False,
                 cache_dir: Path | None = None):
        self.preprocess = preprocess
        # 문서 보정은 매번 같은 결과라 한 번만 계산해 저장합니다. 전처리 코드가 바뀌면 새 폴더를 씁니다.
        self.cache = None
        if cache_dir and (preprocess.rectify or preprocess.normalize):
            code = hashlib.sha1(Path(license_image_util.__file__).read_bytes()).hexdigest()[:10]
            source = hashlib.sha1(str(Path(split_dir).resolve()).encode()).hexdigest()[:10]
            self.cache = Path(cache_dir) / f"r{int(preprocess.rectify)}n{int(preprocess.normalize)}-{code}" / source
        # 학습에만 쓰는 약한 변형. 보정 후에 남는 어긋남과 밝기 차이를 흉내 냅니다. 좌우 반전은 하지 않습니다.
        self.augment = transforms.Compose([
            transforms.RandomAffine(degrees=2, translate=(0.02, 0.02), scale=(0.96, 1.04), fill=128),
            transforms.ColorJitter(brightness=0.15, contrast=0.15)]) if augment else None
        self.items = []
        for index, label in enumerate(LICENSE_LABELS):
            files = sorted(path for path in (Path(split_dir) / label).glob("*") if path.suffix.lower() in EXTENSIONS)
            if not files:
                raise ValueError(f"이미지가 없습니다: {Path(split_dir) / label}")
            self.items += [(path, index) for path in files]

    def __len__(self):
        return len(self.items)

    def _prepared(self, path: Path) -> Image.Image:
        cached = None
        if self.cache:
            # 원본이 다시 만들어지면 크기나 수정 시각이 달라져 새로 계산합니다.
            state = path.stat()
            cached = self.cache / path.parent.name / f"{path.stem}-{state.st_size}-{state.st_mtime_ns}.png"
            if cached.is_file():
                with Image.open(cached) as image:
                    return image.convert("RGB")
        with Image.open(path) as image:
            prepared = license_image_util.prepare_license_image(image, self.preprocess.rectify, self.preprocess.normalize)
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            partial = cached.with_name(f"{cached.name}.{os.getpid()}.tmp")
            prepared.save(partial, "PNG", compress_level=1)
            os.replace(partial, cached)
        return prepared

    def __getitem__(self, index):
        path, label = self.items[index]
        prepared = self._prepared(path)
        if self.augment:
            prepared = self.augment(prepared)
        return transform_image_license_vit(prepared, self.preprocess.image_size), label


def classification_metrics(truths: list[int], predictions: list[int]) -> dict:
    """혼동 행렬(행=정답, 열=예측), 클래스별 지표, 정상 대 위조 의심의 오탐·미탐."""
    size = len(LICENSE_LABELS)
    matrix = [[0] * size for _ in range(size)]
    for truth, prediction in zip(truths, predictions, strict=True):
        matrix[truth][prediction] += 1
    classes = {}
    for index, label in enumerate(LICENSE_LABELS):
        hit = matrix[index][index]
        predicted, actual = sum(row[index] for row in matrix), sum(matrix[index])
        precision = hit / predicted if predicted else 0.0
        recall = hit / actual if actual else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        classes[label] = {"precision": precision, "recall": recall, "f1": f1, "support": actual}
    total = len(truths)
    normal = LICENSE_LABELS.index("normal")
    normal_total = sum(matrix[normal])
    forged_total = total - normal_total
    missed = sum(matrix[index][normal] for index in range(size) if index != normal)
    return {
        "total": total,
        "accuracy": sum(matrix[i][i] for i in range(size)) / total if total else 0.0,
        "macro_f1": sum(item["f1"] for item in classes.values()) / size,
        "classes": classes,
        "confusion_matrix": matrix,
        # 위조 유형을 서로 바꿔 맞혀도 위조 의심으로는 판단한 것으로 봅니다.
        "false_positive_rate": (normal_total - matrix[normal][normal]) / normal_total if normal_total else None,
        "miss_rate": missed / forged_total if forged_total else None,
    }
