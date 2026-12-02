"""이미지 한 장을 분류합니다. backapp 루트에서 실행합니다.

   python scripts/predict_license_vit.py 이미지경로
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from app.config.license_model import WEIGHT_DIR
from app.service.doctor_license_classifier import DoctorLicenseClassifier


def main():
    parser = argparse.ArgumentParser(description="면허증 이미지 분류")
    parser.add_argument("image", type=Path)
    parser.add_argument("--weights", type=Path, default=WEIGHT_DIR)
    args = parser.parse_args()
    result = DoctorLicenseClassifier.load(args.weights).predict(args.image.read_bytes())
    print(f"판정: {result.label_name} ({result.label})")
    for label, score in result.scores.items():
        print(f"  {label:<14} {score * 100:6.2f}%")
    print("점수는 모델의 softmax 값이며 위조 확률이 아닙니다. 면허의 발급 여부는 공식 경로로 확인해야 합니다.")


if __name__ == "__main__":
    main()
