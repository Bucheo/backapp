# 의료진 가입·면허 검토

## 로컬 실행

과거 DB 이관 파일은 정리 전 Git 이력에 보관되어 있습니다. 새 DB의 테이블은 서버 시작 시 ORM으로 생성됩니다. 기존 DB의 컬럼·제약 변경과 데이터 변환은 자동 적용되지 않으므로 해당 도입 시점의 이관 내용을 확인해야 합니다.

관리자 계정과 면허증 전용 비공개 버킷은 각 환경의 `.env`에 설정합니다.

기존 `backapp` 파이썬 환경과 PostgreSQL·Redis를 사용합니다.

```powershell
cd src
uvicorn main:app --reload --port 10000
```

현재 개발 환경에는 전용 비공개 버킷을 설정했습니다. 기존 공개 게시물 버킷은 변경하지 않았습니다. 비밀번호는 `.admin-local-credentials.txt`에만 기록하고 Git에서 제외합니다. 배포 시에는 별도 관리자 계정과 비밀번호를 설정해야 합니다.

## 동작

1. 의료진 소셜 로그인으로 Redis 임시 인증을 생성합니다. 이 단계에서는 회원 DB를 생성하지 않습니다.
2. 병원 검색 결과에서 병원을 선택하고 추가정보를 입력합니다. 중간 입력은 브라우저 메모리에만 있습니다.
3. 면허증 최종 제출 시 서버가 임시 인증의 소셜 식별자를 사용합니다. 클라이언트가 식별자나 승인 상태를 지정할 수 없습니다.
4. 이미지 실제 내용·형식·용량을 검증하고 EXIF를 제거한 JPEG로 비공개 S3에 저장합니다.
5. 의사 DB 저장이 실패하면 이번 업로드 파일을 정리합니다. 성공하면 대기 상태의 회원과 로그인 세션을 생성합니다.
6. 관리자가 본인 인증 후 신청 정보와 120초 유효 서명 URL로 이미지를 검토합니다.
7. 승인 또는 사유를 입력한 반려를 기록합니다. 요청 버전 및 PENDING 상태를 행 잠금으로 확인하여 중복 처리를 막습니다.
8. 반려된 본인은 추가정보 수정과 재제출이 가능하며 제출 차수가 증가합니다. 기존 검토 이력은 유지됩니다.

## 심사 보조 분석

제출 시 EXIF를 지우기 전의 업로드 원본으로 다음을 실행합니다. 결과는 참고용이며 승인·반려를 자동으로 결정하지 않습니다.

1. 메타데이터 검사: 편집 프로그램·생성형 AI 기록, 촬영 후 수정 시각
2. ViT 분류: `DOCTOR_LICENSE_MODEL_DIR`을 지정한 경우에만 실행 (가상 견본으로 학습한 교육용 모델)
3. 접수 저장 후 결과를 `doctor_license_analyses`에 저장 (새 테이블은 서버 시작 시 생성)

- 분석이나 결과 저장이 실패해도 접수는 진행합니다. 분석이 30초를 넘으면 `UNAVAILABLE`로 기록합니다.
- `GET /admin/doctors/{id}`의 `license_analysis`에 현재 제출 차수의 결과를 담습니다. 결과가 없으면 `null`입니다.
- `NO_SIGNAL`은 진본이라는 뜻이 아닙니다. 이름·면허번호 OCR 대조는 아직 없습니다.
- ELA는 휴대폰 촬영본 평가에서 탐지하지 못해 제외했습니다.

## S3

- `DOCTOR_VERIFICATION_S3_BUCKET`: 전용 비공개 버킷
- `APP_ENV`: dev/staging/prod
- Object Key: `{APP_ENV}/doctor-verifications/{요청UUID}/{파일UUID}.jpg`
- 공개 차단 4개 설정이 모두 켜진 버킷에만 업로드합니다.
- 파일 경로에 실명·이메일·면허번호·원본 파일명을 넣지 않습니다.
- `doctor_verification_file_key`에는 Object Key만 저장합니다. 서명 URL은 DB에 보관하지 않습니다.
- 유효하지 않은 S3 설정이나 업로드 실패 시 저장을 중단하며 공개 버킷·로컬 파일로 우회하지 않습니다.
- 취소·퇴원·탈퇴 시 보유기간과 재제출 이력 이미지 정리 정책은 별도로 확정해야 합니다.

## 추가 DB 구조

`doctors`에 `hospital_id`, `doctor_review_status`, `doctor_submitted_at`, `doctor_reviewed_at`, `doctor_rejection_reason`, `doctor_submission_version`을 추가합니다. 소셜 제공자와 제공자 ID에는 고유 인덱스를 추가합니다.

`doctor_verification_reviews`에 검토자·판정·사유·제출 차수·당시 파일 경로·검토 시각을 저장합니다.

기존 `doctor_verification_status` bool과 `doctor_profession`은 이전 코드와의 호환성을 위해 유지합니다. 새 가입의 직종은 서버에서 의사로 고정하고, 승인 bool은 새 상태와 함께 갱신합니다. 기존 승인 상태를 변경하지 않고 새 검토 상태로 옮기는 마이그레이션을 제공합니다.

병원 검색은 현재 등록된 병원 마스터 범위만 제공합니다. 전체 산부인과 기관 데이터 확충은 별도 작업입니다. 현재 병원 종별 컬럼의 DB 값과 ORM enum 값에 불일치가 있으므로, 가입 API는 필요한 병원 ID·이름·주소만 조회하며 해당 값을 변경하지 않습니다.

## API

- GET `/doctors/auth/application`: 신규·반려 본인의 입력 정보
- GET `/doctors/auth/hospitals?query=`: 등록된 병원 검색
- POST `/doctors/auth/apply`: multipart `application` JSON 문자열 + `file`
- GET `/doctors/auth/session`: 승인/대기/반려 상태 및 본인 정보
- POST `/admin/login`, GET `/admin/session`, POST `/admin/logout`
- GET `/admin/doctors?status=PENDING&page=1`
- GET `/admin/doctors/{id}`, GET `/admin/doctors/{id}/license-url`
- POST `/admin/doctors/{id}/review`: decision, submission_version, reason

상태 변경 요청에는 설정된 프론트 Origin을 확인합니다. 관리자 세션은 의료진·일반 회원 세션과 분리하며, 로그인 시도 제한과 HttpOnly 쿠키를 사용합니다.

## 검증

```powershell
$env:PYTHONPATH='src'
python -m unittest discover -s tests -p 'test_doctor*.py' -v
```

이미지 검증·위조 필드 거부·S3 공개 차단·DB 실패 파일 정리·관리자 권한·검토 버전 충돌 및 기존 OAuth 테스트를 포함합니다. 별도로 실제 DB/Redis/S3/API와 브라우저 통합 검증을 수행했습니다. 통합 검증의 소셜 인증 상태는 합성 fixture를 사용하며 외부 OAuth 실제 로그인 검증을 대신하지 않습니다.

사용자가 요청한 네이버 로컬 승인 테스트 계정은 기존 일반 회원의 실제 동일 네이버 앱 식별자를 재사용했습니다. 소속에 개발용 테스트 계정임을 표시하며 실제 면허 심사를 완료했다는 의미는 아닙니다. 관련 재현 스크립트는 정리 전 Git 이력에 보관되어 있습니다.
