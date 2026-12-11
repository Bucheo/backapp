from datetime import date, datetime

from pydantic import BaseModel


# 메인 페이지 "우리의 40주 여정": 산모 본인(보호자는 연결된 산모)의 현재 주수와 출산 예정일
class MainJourneyDTO(BaseModel):
    pregnancy_id: int
    gestational_weeks: int  # 현재 임신 주수
    gestational_days: int  # 현재 임신 일수 (0~6)
    due_date: date  # 출산 예정일


# 메인 페이지 "이 달의 일정" 한 건
class MainScheduleDTO(BaseModel):
    id: int
    source: str  # calendar(산모 캘린더) | reservation(병원 예약)
    title: str
    scheduled_at: datetime


# 메인 페이지 "이 달의 일정": 이번 달(KST) 전체 건수와 화면에 보여줄 일부 목록
class MainMonthScheduleDTO(BaseModel):
    total_count: int
    items: list[MainScheduleDTO] = []


# 메인 페이지 "이런 글이 인기있어요" 카드 한 장
class MainPopularPostDTO(BaseModel):
    id: int
    category: str  # 게시판 값 (pregnancy, parenting, neighborhood, health, living)
    title: str
    author_name: str
    thumbnail_url: str | None = None  # 첨부 사진이 없으면 None


# 메인 페이지 전체 응답
class MainPageDTO(BaseModel):
    is_logged_in: bool
    is_guardian: bool = False  # 본인 임신이 없는 보호자. journey 가 있으면 연결된 산모의 정보입니다.
    journey: MainJourneyDTO | None = None  # 비로그인 또는 진행 중인 임신이 없으면 None
    month_schedule: MainMonthScheduleDTO | None = None  # journey 와 같은 조건
    # 출산(정상·조산)이 확정된 임신. 주수는 출산일 기준이며, 진행 중인 임신이 있으면 None
    birth_journey: MainJourneyDTO | None = None
    popular_posts: list[MainPopularPostDTO] = []
