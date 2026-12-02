# 면허증 분류 ViT (교육용)

`google/vit-base-patch16-224`를 미세조정해 **가상 견본** 면허증을 `normal`, `fake_document`, `tampered_info`, `replaced_face`로 분류합니다. 의료진 제출 흐름에서는 `DOCTOR_LICENSE_MODEL_DIR`을 지정한 서버에서만 심사 보조로 실행합니다(`DOCTOR_VERIFICATION.md`).

## 준비

`transformers`, `torch`, `torchvision`과 서버 의존성이 필요합니다. GPU로 학습하려면 CUDA용 PyTorch를 설치합니다. 설치 후 `torch.cuda.is_available()`이 `True`인지 확인합니다.

## 실행 (backapp 루트)

```powershell
python scripts/generate_license_dataset.py --sources 500
python scripts/train_license_vit.py
python scripts/evaluate_license_vit.py
python scripts/predict_license_vit.py data/license_dataset/test/normal/<파일>.jpg
$env:PYTHONPATH='src'; python -m unittest discover -s tests -p 'test_doctor_license*.py'
```

- 데이터셋 `data/license_dataset/`과 가중치 `src/app/weight/doctor_license_vit/`는 Git에서 제외합니다.
- 원본 문서 번호 단위로 train/val/test를 70/15/15로 나눕니다.
- 데이터셋 생성은 빈 폴더에만 합니다.

## 첫 실험 결과 (2026-12-01, seed 0)

학습 1,400장, 검증 300장, 검증 Macro F1이 가장 높은 7 epoch 모델(0.9670)을 평가했습니다.

| test 300장 | 값 |
|---|---|
| Accuracy | 0.9833 (295/300) |
| Macro F1 | 0.9835 |
| 정상 문서를 위조로 판단 | 0/75 |
| 위조 문서를 정상으로 판단 | 5/225 |

## 결과의 한계

- train과 test를 **같은 생성기**로 만들었습니다. 실제 면허증이나 사람이 만든 위조본의 성능이 아닙니다.
- 교체 사진의 밝은 테두리, 덮어쓴 글자의 배경 조각, 위조 양식의 색과 배치처럼 생성기가 남긴 흔적을 학습했을 수 있습니다.
- 인물은 도형 그림이며 양식은 실제 면허증을 모사하지 않습니다.
- softmax 점수는 위조 확률이 아닙니다. 판별 불가 기준 0.65는 조정하지 않았고, 위 평가에는 적용하지 않았습니다.
- 면허의 실제 발급 여부와 소유자 신원은 확인하지 못합니다.

## 강건성 시험

`python scripts/stress_license_vit.py --sources 200`으로 새 원본 문서에서 생성 조건을 바꿔 시험합니다. 위 모델의 결과(위조로 판단한 비율, 조건당 200장)입니다.

| 조건 | 기준 | 조건 변경 후 |
|---|---|---|
| 정상 → 종이색만 변경 | 1.5% | 16.5% |
| 정상 → 촬영 악화 | 1.5% | **98.0%** |
| 정보 변조 → 배경색 일치 | 95.0% | **9.5%** |
| 정보 변조 → 글자 모양 일치 | 95.0% | 92.5% |
| 정보 변조 → 배경·글자 일치 | 95.0% | **1.5%** |
| 사진 교체 → 테두리 제거 | 95.0% | 86.5% |
| 사진 교체 → 정렬·밝기 일치 | 95.0% | 24.5% |
| 사진 교체 → 흔적 모두 제거 | 95.0% | **1.0%** |
| 문서 위조(요소 하나만 변경) | 100% | 제목 7.5% ~ 표식 100% |

- 정보 변조 탐지는 덮어쓴 배경 조각에, 사진 교체 탐지는 정렬·밝기 차이에 크게 의존합니다.
- 촬영 조건이 학습 범위를 벗어나면 대부분 위조로 판단합니다. 이 조건의 위조 탐지율 100%는 성능으로 볼 수 없습니다.
- 흔적을 모두 없앤 교체·변조본은 원본과 내용만 달라, 이미지 한 장으로는 구분할 근거가 거의 없습니다. 입력 정보 대조(OCR)와 공식 면허 확인이 필요합니다.

## 다양한 조건으로 재학습 (2026-12-01)

```powershell
python scripts/generate_license_dataset.py --profile diverse --sources 1000 --output data/license_dataset_diverse
python scripts/train_license_vit.py --data data/license_dataset_diverse --output src/app/weight/doctor_license_vit_diverse --epochs 15 --patience 4
python scripts/stress_license_vit.py --weights src/app/weight/doctor_license_vit_diverse --suite holdout
```

학습 2,800장, 검증 600장. 데이터 양과 조건을 함께 바꿨으므로 어느 쪽의 효과인지 분리할 수 없습니다.

| 시험 (위조로 판단한 비율) | 기존 | 재학습 |
|---|---|---|
| 기본 test 정확도 | 98.3% | 96.7% |
| 기본 test 정상 오탐 | 0.0% | 10.7% |
| diverse test 정확도 | 미측정 | 83.0% (정상 오탐 20.7%) |
| 미학습 · 정상 · 원근 왜곡 | 96.0% | 100.0% |
| 미학습 · 정상 · 그림자·빛 반사 | 84.5% | 47.0% |
| 미학습 · 정상 · 노이즈 | 89.5% | 12.0% |
| 미학습 · 정상 · 색 조명 | 53.5% | 15.5% |
| 정보 변조 · 배경색 일치 (탐지) | 9.5% | 66.5% |
| 사진 교체 · 정렬·밝기 일치 (탐지) | 24.5% | 56.5% |

- 오탐이 여전히 높아 어느 모델도 판정에 쓸 수 없습니다. 서버 설정의 기본 가중치는 기존 모델 경로 그대로입니다.
- 원근 왜곡에서는 정상 문서를 모두 위조로 판단합니다. 이 조건을 학습에 넣으면 더 이상 미학습 시험으로 쓸 수 없습니다.

## 문서 보정 전처리와 최종 비교 (2026-12-01)

`app/util/license_image_util.py`: 문서 네 모서리를 찾아 원근을 펴고(못 찾으면 원본 사용), 종이색을 기준으로 완만한 조명·색 변화를 보정합니다. 전처리 설정은 가중치 폴더의 `license_preprocess.json`에 저장하며, 파일이 없는 이전 가중치는 전처리 없이 실행합니다. `opencv-python-headless`와 `numpy`가 필요합니다.

```powershell
python scripts/train_license_vit.py --data data/license_dataset_diverse --output src/app/weight/doctor_license_vit_a224 --epochs 15 --patience 4 --workers 8 --augment --rectify --normalize --image-size 224
python scripts/stress_license_vit.py --weights src/app/weight/doctor_license_vit_a224 --suite final
```

diverse 검증 Macro F1: 보정+조명 224 **0.894**(선택), 보정+조명 384 0.868, 보정만 384 0.849. 세 구성 모두 15 epoch 상한까지 학습했습니다.

| 시험 | 기존 | diverse 재학습 | 선택(a224) |
|---|---|---|---|
| 기본 test 정확도 | 98.3% | 96.7% | 98.7% |
| diverse test 정확도 | 62.8% | 83.0% | 88.5% |
| 최종 · 정상 오탐 (1,000장) | 64.0% | 66.1% | **22.0%** |
| 최종 · 무늬 배경 정상 오탐 | 94.0% | 98.0% | 4.5% |
| 최종 · 밝은 배경 정상 오탐 | 94.0% | 96.5% | 6.0% |
| 최종 · 손떨림 정상 오탐 | 4.5% | 21.5% | 24.5% |
| 최종 · 저화질 재전송 정상 오탐 | 27.5% | 17.0% | 12.5% |
| 최종 · 복합 조건 정상 오탐 | 100% | 97.5% | 62.5% |

- 최종 조건은 모델을 평가하기 전에 정했고 선택에는 쓰지 않았습니다. 이 결과를 보고 모델을 고치면 새 시험 조건이 필요합니다.
- 흔적을 모두 없앤 변조의 탐지율(7.0~8.5%)은 정상 오탐률(9.0%) 수준으로, 탐지하지 못합니다.
- 모두 같은 가상 견본 생성기의 결과이며 실제 면허증 성능이 아닙니다.

## 편집 흔적 분석기

메타데이터·ELA 검사(`app/service/doctor_license_analyzer.py`)는 별도 기능이며 `scripts/evaluate_license_analyzer.py`로 평가합니다. ELA는 압축 이력에 크게 의존하므로 신호가 없다는 것을 정상으로 표시하지 않습니다.
