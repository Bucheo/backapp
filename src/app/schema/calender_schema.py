from pydantic import BaseModel, Field, field_validator
from datetime import date, datetime, timedelta, timezone

# VO (ERD 테이블: calenders / 캘린더)
class CalenderVO(BaseModel):
    id: int

    calender_date: datetime

    pregnancy_id: int


# VO (ERD 테이블: calender_schedules / 캘린더 일정)
class CalenderScheduleVO(BaseModel):
    id: int

    calender_schedule_time: datetime
    calender_schedule_title: str
    calender_schedule_memo: str | None = None
    calender_place: str | None = None
    calender_push: bool = False

    calender_id: int


KST = timezone(timedelta(hours=9))  # UTC+9


# 시간대가 없는 값은 KST로 간주하고, 과거 일시는 허용하지 않는다.
def _validate_future_time(value: datetime | None) -> datetime | None:
    if value is None:
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=KST)
    if value <= datetime.now(KST):
        raise ValueError("일정 시간은 현재 시각 이후여야 합니다.")
    return value


# 1. 일정 등록 (pregnancy_id는 받지 않고 로그인한 회원의 임신 정보로 서버에서 지정,
#    일정 시간의 날짜(KST)에 해당하는 캘린더 행은 서버가 찾거나 만든다)
class CalenderScheduleCreateDTO(BaseModel):
    calender_schedule_time: datetime
    calender_schedule_title: str = Field(min_length=1, max_length=100)
    calender_schedule_memo: str | None = None
    calender_place: str | None = None
    calender_push: bool = False  # True면 하루 전 18시, 1시간 전 두 번 알람

    @field_validator("calender_schedule_time")
    @classmethod
    def check_time(cls, value: datetime) -> datetime:
        return _validate_future_time(value)


# 2. 일정 수정 (보낸 필드만 수정)
class CalenderScheduleUpdateDTO(BaseModel):
    calender_schedule_time: datetime | None = None
    calender_schedule_title: str | None = Field(default=None, min_length=1, max_length=100)
    calender_schedule_memo: str | None = None
    calender_place: str | None = None
    calender_push: bool | None = None

    @field_validator("calender_schedule_time")
    @classmethod
    def check_time(cls, value: datetime | None) -> datetime | None:
        return _validate_future_time(value)


# 3. 일정 응답
class CalenderScheduleResponseDTO(BaseModel):
    id: int
    calender_id: int
    calender_schedule_time: datetime
    calender_schedule_title: str
    calender_schedule_memo: str | None = None
    calender_place: str | None = None
    calender_push: bool

    class Config:
        from_attributes = True


# 4. 캘린더에 함께 보여줄 병원 검진 기록 (읽기 전용, id와 제목만)
class CalenderPrenatalRecordDTO(BaseModel):
    id: int
    pren_record_title: str

    class Config:
        from_attributes = True


# 5. 캘린더에 함께 보여줄 증상 일지 (읽기 전용, id와 증상 제목만)
class CalenderSymptomRecordDTO(BaseModel):
    id: int
    symptoms: list[str] = []


# 6. 날짜별 상세 (해당 날짜의 일정 + 진료 기록 + 증상 일지)
class CalenderDayResponseDTO(BaseModel):
    date: date
    schedules: list[CalenderScheduleResponseDTO]
    prenatal_records: list[CalenderPrenatalRecordDTO]
    symptom_records: list[CalenderSymptomRecordDTO]


# 7. 월별 조회용 기록 (날짜별로 달력 칸에 제목을 보여주기 위해 date를 함께 내려준다)
class CalenderMonthPrenatalRecordDTO(CalenderPrenatalRecordDTO):
    date: date


class CalenderMonthSymptomRecordDTO(CalenderSymptomRecordDTO):
    date: date


# 8. 월별 조회 (일정 목록 + 날짜가 붙은 진료 기록/증상 일지 목록)
class CalenderMonthResponseDTO(BaseModel):
    year: int
    month: int
    schedules: list[CalenderScheduleResponseDTO]
    prenatal_records: list[CalenderMonthPrenatalRecordDTO]
    symptom_records: list[CalenderMonthSymptomRecordDTO]
