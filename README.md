# 🤰 NESTEP 임신·출산 통합 케어 플랫폼 - Backend

**임신·출산 통합 케어 서비스 NESTEP**의 백엔드입니다.
임신 주차 관리, 증상·검진 기록, AI 조산 위험도 예측, 의료진 연동, 병원 지도, 커뮤니티, 베이비샵, 정부 지원 정책 안내까지 제공합니다.

<br>

## ✨ 주요 기능

### 👩 산모 · 보호자
| 기능 | 설명 |
|---|---|
| **소셜 로그인** | 카카오 · 네이버 · 구글 OAuth (웹/앱 리다이렉트 분리), JWT + Redis 토큰 관리 |
| **임신 정보 관리** | 출산 예정일·임신 주차 자동 계산, 태아 정보, 임신 종료(출산 결과) 기록 |
| **캘린더 · 증상 기록** | 검진·방문 일정 관리, 일별 증상 기록 |
| **산전 검진 기록** | 혈압·체중 등 검진 결과 입력 및 이력 조회 |
| **AI 위험도 예측** | 검진 데이터를 바탕으로 조산 / 산모 위험도 예측 및 분류 |
| **보호자 연동** | 보호자 초대·권한 관리, 보호자 알림 |
| **병원 지도** | 전국 산부인과·병원 데이터 기반 주변 병원 검색 |
| **커뮤니티** | 게시글 · 댓글 · 장소 태그 · 신고 기능 |
| **베이비샵** | 상품 · 장바구니 · 쿠폰 · 주문 · 결제(PG) · 리뷰 · 문의 · 반품 |
| **정부 지원 정책** | 공공데이터포털(정부24) 혜택 정보 자동 수집 · 맞춤 신청 기간 안내 |
| **알림** | 방문 일정 리마인더, FCM 푸시 알림 |

### 🩺 의료진
| 기능 | 설명 |
|---|---|
| **의료진 가입 · 면허 검증** | 면허증 업로드(S3), 관리자 검토, AI 이미지 위조 판별 |
| **산모 연결 요청** | 의료진 ↔ 산모 연결 요청 및 수락 |
| **검진 기록 열람 · 작성** | 산모 동의 기반 기록 열람, 검진 입력, 비공개 메모 |
| **기록 정정 · 수정 이력** | 검진 기록 수정 시 리비전(이력) 관리 |
| **방문 일정 관리** | 산모 방문 일정 등록 및 알림 연동 |
| **공유 정보 조회** | 산모 증상 · 보호자 연락처 조회 |

### 🛠️ 관리자
- 관리자 계정 로그인
- 의료진 면허 검토 · 승인
- **AI 면허증 이미지 위조 판별** (의심 영역 히트맵 제공) 및 AI·관리자 판정 비교 로그
- 지원 정책 수집 관리

<br>

## 🧰 기술 스택

| 구분 | 기술 |
|---|---|
| **Language** | ![Python](https://img.shields.io/badge/Python_3.12-3776AB?style=flat-square&logo=python&logoColor=white) |
| **Framework** | ![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white) ![Uvicorn](https://img.shields.io/badge/Uvicorn-499848?style=flat-square&logo=gunicorn&logoColor=white) ![Pydantic](https://img.shields.io/badge/Pydantic_v2-E92063?style=flat-square&logo=pydantic&logoColor=white) |
| **Database** | ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white) ![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy_2.0_(async)-D71F00?style=flat-square&logo=sqlalchemy&logoColor=white) |
| **Cache / Token** | ![Redis](https://img.shields.io/badge/Redis-DC382D?style=flat-square&logo=redis&logoColor=white) |
| **Storage** | ![AWS S3](https://img.shields.io/badge/AWS_S3-569A31?style=flat-square&logo=amazons3&logoColor=white) |
| **AI / ML** | ![PyTorch](https://img.shields.io/badge/PyTorch-EE4C2C?style=flat-square&logo=pytorch&logoColor=white) ![XGBoost](https://img.shields.io/badge/XGBoost-189FDD?style=flat-square) ![CatBoost](https://img.shields.io/badge/CatBoost-FFCC00?style=flat-square) ![LightGBM](https://img.shields.io/badge/LightGBM-02569B?style=flat-square) |
| **Auth** | JWT (PyJWT, python-jose), bcrypt, OAuth 2.0 (Kakao · Naver · Google) |
| **Push** | Firebase Cloud Messaging |
| **Dev Tools** | Conda, pytest, ngrok |

<br>

## 🏗️ 시스템 구조

```
┌──────────────┐   ┌──────────────┐   ┌──────────────┐
│  산모·보호자  │   │   의료진 웹   │   │  관리자 웹    │
│ (Web / App)  │   │              │   │              │
└──────┬───────┘   └──────┬───────┘   └──────┬───────┘
       └──────────────────┼──────────────────┘
                          ▼
                ┌───────────────────┐
                │  FastAPI Backend  │──── AI 위험도 예측 (PyTorch · XGBoost · CatBoost)
                └─────────┬─────────┘──── 면허증 위조 판별 서비스 (PyTorch · timm, :8765)
       ┌──────────┬───────┼──────────┬──────────────┐
       ▼          ▼       ▼          ▼              ▼
  PostgreSQL    Redis   AWS S3   Firebase FCM   공공데이터포털(정부24)
```

**레이어 구조**: `API(Router)` → `Service` → `Repository` → `Model(ORM)`
요청/응답 검증은 `Schema(Pydantic)`, 인증은 `Dependency`에서 처리합니다.

<br>

## 📁 프로젝트 구조

```
backapp/
├── src/
│   ├── main.py                 # FastAPI 앱 진입점 (lifespan, 라우터 등록)
│   └── app/
│       ├── api/                # 라우터 (엔드포인트)
│       │   ├── shop/           #   베이비샵 (상품·장바구니·주문·결제·리뷰·문의·쿠폰)
│       │   └── support/        #   정부 지원 정책
│       ├── service/            # 비즈니스 로직 (AI 예측, 알림 스케줄러 등)
│       ├── repository/         # DB 접근 계층
│       ├── model/              # SQLAlchemy ORM 모델
│       ├── schema/             # Pydantic 요청/응답 스키마
│       ├── dependency/         # 인증 등 의존성 주입
│       ├── infrastructure/     # PostgreSQL · Redis · S3 · PG · 외부 API 클라이언트
│       ├── config/             # AI 모델 가중치 · 서빙 설정 · 위험 피처 정의
│       ├── security/           # CORS · 보안 헤더
│       ├── enum/               # 열거형
│       └── util/               # 임신 주차·예정일 계산, JWT, 이미지 처리 등
├── migrations/                 # SQL 마이그레이션
├── scripts/                    # 시드 데이터 · 동기화 스크립트
├── data/                       # 병원 CSV, 임신 가이드, 상품 데이터
├── tests/                      # pytest 테스트
├── environment.yaml            # Conda 환경 정의
├── requirements-risk.txt       # 모델 추론 추가 패키지
└── .env.example                # 환경 변수 템플릿
```

<br>

## 🧠 AI 위험도 예측 모델

산전 검진 데이터를 기반으로 **조산(Preterm) 위험도**와 **산모 위험도**를 예측합니다.

### 입력 피처
| 피처 | 설명 |
|---|---|
| `maternal_age_years` | 산모 나이 |
| `parity` | 출산 경험 횟수 |
| `systolic_bp_mmhg` / `diastolic_bp_mmhg` | 수축기 / 이완기 혈압 |
| `gestational_age_at_visit_weeks` | 검진 시 임신 주수 |
| `maternal_weight_kg` | 산모 체중 |
| `prior_preterm` | 이전 조산 이력 |

### 모델 구성
| 모델 | 비고 |
|---|---|
| 로지스틱 회귀 | PyTorch |
| 랜덤 포레스트 | |
| XGBoost | |
| MLP 신경망 | PyTorch |
| Tabular ResNet | PyTorch |
| **앙상블 (Soft Voting)** | ✅ 최종 서빙 모델 (`cpp-voting-v2`) |
| 앙상블 (Stacking) | 비교 실험 |

- 학습 데이터: 약 **5.2만 건** (train 41,483 / test 10,419)
- 확률 보정(Calibration) 적용 후 서빙
- 산모 위험도 모델은 **CatBoost / LightGBM** 기반
- 예측 결과는 위험도 단계(Triage)로 분류되어 산모·의료진 화면에 제공됩니다.

> ⚠️ 본 예측 결과는 참고용이며 의학적 진단을 대체하지 않습니다.

<br>

## 🔍 의료진 면허증 이미지 위조 판별 AI

관리자가 의료진 가입 신청을 검토할 때, 제출된 **면허증 이미지의 편집·합성 흔적**을 AI로 분석해 판단을 돕습니다.

### 동작 흐름
```
관리자 "이미지 위조 분석 실행"
        │
        ▼
POST /admin/doctors/{doctor_id}/license-forgery-check
        │  ① S3에서 면허증 이미지 임시 URL(120초) 발급 후 다운로드
        │  ② 위조 판별 서비스(image-verification)의 /verify 로 전송 (X-API-Key 인증)
        ▼
위조 판별 서비스 (PyTorch · timm, 별도 프로세스)
        │  위조 점수 · 의심 영역 · 히트맵 반환
        ▼
관리자 화면에 결과 표시 → 관리자가 최종 승인 / 반려
```

### 분석 결과
| 항목 | 설명 |
|---|---|
| `score` | 이미지 전체의 위조 점수 |
| `seg_max` | 픽셀 단위 위조 영역 분할(Segmentation) 결과의 최댓값 |
| `regions` | 위조가 의심되는 영역 좌표와 영역별 점수 |
| `heatmap_png` | 의심 영역 히트맵 이미지 |
| `thresholds` | 판정 기준값 (`review`, `high_risk`) |

### 판정 단계
| 단계 | 표시 | 의미 |
|---|---|---|
| `NO_SIGNAL` | 특이 신호 없음 | 편집 흔적이 두드러지지 않음 (**진본 확인이 아님**) |
| `REVIEW` | 추가 확인 필요 | 일부 영역에서 편집·합성 흔적 감지 |
| `HIGH_RISK` | 위조 의심 높음 | 편집·합성 흔적이 강하게 감지됨 |

### AI 판정 · 사람 판정 기록
- AI 결과와 관리자의 최종 판정(승인/반려)을 `license_forgery_logs` 테이블에 **의료진 · 제출 회차 단위**로 함께 저장합니다.
- 개인정보 보호를 위해 **이미지 · 이름 · 연락처는 저장하지 않고** 의료진 id와 제출 회차만 남깁니다.
- `GET /admin/forgery-log`에서 AI 판정과 관리자 판정의 일치율을 확인할 수 있고, CSV로 내보낼 수 있습니다 (`/admin/forgery-log/export.csv`).
- 이 기록은 판정 기준값을 조정하고 모델 성능을 검증하는 데 사용합니다.

### 서비스 실행
- 백엔드를 시작하면 위조 판별 서비스(`image-verification` 저장소)도 **자동으로 함께 실행**됩니다 (기본 포트 `8765`).
- 서비스 코드나 `FORGERY_API_KEY`가 없으면 건너뛰고, 실행에 실패해도 백엔드는 정상적으로 시작됩니다.

| 환경 변수 | 설명 |
|---|---|
| `FORGERY_API_KEY` | 위조 판별 서비스 인증 키 |
| `FORGERY_SERVICE_URL` | 서비스 주소 (기본 `http://127.0.0.1:8765`) |
| `FORGERY_SERVICE_DIR` | 서비스 코드(`api.py`) 경로 (기본: backapp 옆 `image-verification/ai-training/serving`) |
| `FORGERY_PYTHON` | torch · timm이 설치된 Python 경로 (비우면 백엔드와 같은 Python) |
| `FORGERY_MODEL_ID` | 로그에 남길 모델 버전 |

> ⚠️ AI 분석 결과는 **참고용**이며, 최종 승인 여부는 반드시 관리자가 직접 확인해 결정합니다.

<br>

## 🔗 API 개요

서버 실행 후 아래에서 전체 API 문서를 확인할 수 있습니다.
- Swagger UI: `http://localhost:10000/docs`
- ReDoc: `http://localhost:10000/redoc`

| Prefix | 설명 |
|---|---|
| `/auth` | 회원 소셜 로그인 · 토큰 |
| `/users` | 회원 정보 · 마이페이지 · 보호자 |
| `/main` | 메인 페이지 |
| `/pregnancies` | 임신 정보 · 캘린더 · 증상 · 의료진 연결/공유/열람 동의 |
| `/prenatal-records` | 산전 검진 기록 · 위험도 예측 |
| `/ai` | AI 관련 기능 |
| `/maps` | 병원 지도 검색 |
| `/communities` | 커뮤니티 게시글 · 댓글 |
| `/babyshop` | 베이비샵 (상품 · 장바구니 · 주문 · 결제 · 리뷰 · 문의 · 쿠폰) |
| `/support-policies` | 정부 지원 정책 조회 |
| `/doctors`, `/doctors/auth` | 의료진 가입 · 로그인 · 면허 검증 |
| `/doctors/auth/workspace` | 의료진 업무 공간 (산모 · 기록 · 일정 · 공유 정보) |
| `/admin` | 관리자 |
| `/s3` | 파일 업로드 |

<br>

## 🚀 시작하기

### 1. 사전 준비
- [Miniconda / Anaconda](https://docs.conda.io/)
- PostgreSQL
- Redis
- AWS S3 버킷

### 2. 저장소 클론
```bash
git clone https://github.com/kdt-Pororo/backapp.git
cd backapp
```

### 3. 가상환경 생성
```bash
conda env create -f environment.yaml
conda activate backapp

# 기존 환경에 모델 추론 패키지만 추가할 경우
python -m pip install -r requirements-risk.txt
```
> GPU(CUDA) / CPU / Intel XPU 환경에 따라 `environment.yaml`의 PyTorch 항목 주석을 조정하세요.

### 4. 환경 변수 설정
`.env.example`을 복사해 `.env`를 만들고 값을 채웁니다.
```bash
cp .env.example .env
```

| 구분 | 주요 변수 |
|---|---|
| DB | `POSTGRESQL_DATABASE_URL` |
| JWT | `SECRET_KEY`, `ALGORITHM`, `REFRESH_TOKEN_PREFIX`, `TOKEN_BLACKLIST_PREFIX` |
| Redis | `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB`, `REDIS_PASSWORD` |
| AWS | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `AWS_S3_BUCKET` |
| OAuth | `GOOGLE_*`, `KAKAO_*`, `NAVER_*` (웹 `*_REDIRECT_URI` / 앱 `*_APP_REDIRECT_URI`) |
| 의료진·관리자 | `DOCTOR_FRONTEND_URL`, `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `DOCTOR_VERIFICATION_S3_BUCKET` |
| 지원 정책 | `SUPPORT_GOV24_API_KEY`, `SUPPORT_SCHEDULER_ENABLED`, `SUPPORT_SCHEDULE_TIME` |
| 위조 판별 | `FORGERY_API_KEY`, `FORGERY_PYTHON` (선택: `FORGERY_SERVICE_URL`, `FORGERY_SERVICE_DIR`) |

> 🔒 `.env`, API 키, Firebase 서비스 계정 키는 절대 커밋하지 마세요.

### 5. 서버 실행
```bash
cd src
uvicorn main:app --reload --port 10000
```

서버가 시작되면 테이블 생성, 병원 데이터·더미 데이터 시드, Redis·S3 연결, 알림/정책 수집 스케줄러가 자동으로 실행됩니다.

### 6. (선택) 모바일 앱 연동
실기기에서 소셜 로그인·푸시 알림을 테스트하려면 ngrok으로 로컬 서버를 외부에 노출합니다.
```bash
ngrok http --domain=<내도메인> 127.0.0.1:10000
```
자세한 방법은 [TEAM_SETUP_NGROK_FIREBASE.md](TEAM_SETUP_NGROK_FIREBASE.md)를 참고하세요.

<br>

## 🧪 테스트

```bash
pytest tests
```

인증, 임신·검진 기록, 위험도 예측, 의료진 기능, 보호자 권한, 베이비샵 주문·결제, 지원 정책 수집 등에 대한 테스트가 포함되어 있습니다.

<br>

## 📚 관련 문서

| 문서 | 내용 |
|---|---|
| [TEAM_SETUP_NGROK_FIREBASE.md](TEAM_SETUP_NGROK_FIREBASE.md) | ngrok · 개발 빌드 · Firebase 푸시 세팅 가이드 |
| [DOCTOR_VERIFICATION.md](DOCTOR_VERIFICATION.md) | 의료진 가입 · 면허 검토 |
| [DOCTOR_PATIENT_REQUESTS.md](DOCTOR_PATIENT_REQUESTS.md) | 의료진 · 산모 연결 요청 |
| [DOCTOR_RECORD_ACCESS.md](DOCTOR_RECORD_ACCESS.md) | 의료진 산모 조회 · 검진 기록 열람 |
| [DOCTOR_RECORD_RISK_FOUNDATION.md](DOCTOR_RECORD_RISK_FOUNDATION.md) | 검진 입력과 위험도 모델 |
| [DOCTOR_RECORD_REVISIONS.md](DOCTOR_RECORD_REVISIONS.md) | 검진 기록 정정 · 수정 이력 |
| [DOCTOR_APPOINTMENTS.md](DOCTOR_APPOINTMENTS.md) | 의료진 방문 일정 |
| [DOCTOR_SHARED_CONTEXT.md](DOCTOR_SHARED_CONTEXT.md) | 산모 증상 · 보호자 연락처 조회 |

<br>

## 👥 Team

| 이름 | 역할 | GitHub |
|---|---|---|
| **오승현** | **백엔드** — 회원 · 소셜 로그인(OAuth/JWT), 임신 정보 · 홈 화면, 캘린더, 산전 검진 기록, 임신 종료 처리, 산모 건강 위험도 예측 모델<br>**산모 웹** — 임신 등록 · 상세 화면, 온보딩, 마이페이지, 커뮤니티 화면, 베이비샵 상세 · 주문 화면<br>**의료진 웹** — 산모 관리 종료 처리, 예측 결과 안내 · 산모 메뉴 개선<br>**모바일** — 로그인 · 회원, 마이페이지, 임신 정보, 캘린더, 커뮤니티 화면, 앱 공통 레이아웃  | [@shoh03](https://github.com/shoh03) |
| **오준승** | **백엔드** — 병원 지도, 의료진 가입 · 로그인, 산모 연결 요청, 검진 기록 작성 · 열람 · 수정 이력, 방문 일정 · 알림, 조산 예측 모델, 위험도 예측 연동<br>**산모 웹** — 임신 상세 화면, 병원 찾기(지도), 마이페이지, 의료진 연결 화면<br>**의료진 웹** — 의료진 웹 전반 (온보딩 · 면허 제출, 대시보드, 산모 연결 · 상세, 검진 기록 작성 · 정정, 위험도, 방문 일정, 공유 기록 열람)<br>**관리자 웹** — 관리자 앱 초기 구성, 의료진 신청 검토 화면, 진료기록 접근 감사 화면<br>**모바일** — 병원 찾기(지도), 알림, 마이페이지 | [@jin05103-prog](https://github.com/jin05103-prog) |
| **박지호** | **백엔드** — 커뮤니티(게시글 · 댓글 · 신고), 관리자 페이지 · 계정, 면허증 위조 판별 AI 및 해당 AI 연동<br>**산모 웹** — 커뮤니티 (피드 · 게시글 · 댓글)<br>**관리자 웹** — 관리자 화면 전반 (레이아웃 · 대시보드 · 회원 · 신고 · 병원 · 베이비샵), 의료진 검토 · AI 위조 분석 화면<br>**모바일** — 커뮤니티 (게시글 · 작성 · 수정) | [@Bucheo](https://github.com/Bucheo) |
| **이시우** | **백엔드** — 메인 페이지, 증상 기록<br>**산모 웹** — 메인 페이지, 증상 기록 화면<br>**모바일** — 증상 기록, 하단 내비게이션 | [@2-si-u](https://github.com/2-si-u) |  
| **이예나** | **백엔드** — 베이비샵, 정부 지원 정책 수집<br>**산모 웹** — 베이비샵, 임신 가이드 · 지원 정책 화면<br>**모바일** — 베이비샵, 임신 가이드 · 지원 정책 | [@LEE0202020](https://github.com/LEE0202020) |

---

<p align="center">© 2026 kdt-Pororo. All rights reserved.</p>
