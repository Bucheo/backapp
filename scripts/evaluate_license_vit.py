"""학습에 쓰지 않은 test 분할로 면허증 ViT를 평가합니다. backapp 루트에서 실행합니다.

   python scripts/evaluate_license_vit.py

예측은 가장 높은 점수의 클래스입니다. 판별 불가 기준(MIN_CONFIDENCE)은 적용하지 않습니다.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from torch.utils.data import DataLoader

from app.config.license_model import LICENSE_LABELS, WEIGHT_DIR
from app.service.doctor_license_classifier import DoctorLicenseClassifier
from app.util.license_dataset_util import LicenseDataset, classification_metrics
from train_license_vit import predict_split, single_thread_opencv


def report(metrics: dict) -> str:
    lines = [f"평가 이미지 {metrics['total']}장",
        f"Accuracy {metrics['accuracy']:.4f} · Macro F1 {metrics['macro_f1']:.4f}",
        f"정상 문서를 위조로 판단: {metrics['false_positive_rate']:.4f}",
        f"위조 문서를 정상으로 판단: {metrics['miss_rate']:.4f}", "",
        "| 클래스 | Precision | Recall | F1 | 개수 |", "|---|---|---|---|---|"]
    lines += [f"| {label} | {item['precision']:.4f} | {item['recall']:.4f} | {item['f1']:.4f} | {item['support']} |"
        for label, item in metrics["classes"].items()]
    lines += ["", "혼동 행렬 (행=정답, 열=예측)", "", "| | " + " | ".join(LICENSE_LABELS) + " |",
        "|---" * (len(LICENSE_LABELS) + 1) + "|"]
    lines += [f"| {label} | " + " | ".join(map(str, row)) + " |"
        for label, row in zip(LICENSE_LABELS, metrics["confusion_matrix"])]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="면허증 분류 ViT 평가")
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "license_dataset" / "test")
    parser.add_argument("--weights", type=Path, default=WEIGHT_DIR)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--output", type=Path, help="결과 폴더. 생략하면 가중치 폴더")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    output = args.output or args.weights
    output.mkdir(parents=True, exist_ok=True)
    classifier = DoctorLicenseClassifier.load(args.weights)
    dataset = LicenseDataset(args.data, classifier.preprocess, cache_dir=ROOT / "data" / "license_dataset_cache")
    loader = DataLoader(dataset, args.batch_size, num_workers=args.workers,
        pin_memory=classifier.device == "cuda", worker_init_fn=single_thread_opencv)
    truths, predictions, _ = predict_split(classifier.model, loader, classifier.device)
    metrics = classification_metrics(truths, predictions)
    (output / "evaluation.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    text = report(metrics)
    (output / "evaluation.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
