from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))  # UTC+9


# 기준일(마지막 생리 시작일)부터 오늘까지 경과한 날짜를 (주, 일)로 계산합니다. 예) 216일 -> (30, 6)
def calc_gestation(reference: datetime, today: date | None = None) -> tuple[int, int]:
    today = today or datetime.now(KST).date()
    elapsed = max(0, (today - reference.astimezone(KST).date()).days)
    return elapsed // 7, elapsed % 7


MAX_GESTATIONAL_WEEKS = 42  # 임신 주수는 42주까지만 허용합니다(43주 이상은 등록·수정 불가).


# 기준일(마지막 생리 시작일)로 계산한 주수가 43주 이상인지 확인합니다.
def exceeds_max_gestation(reference: datetime, today: date | None = None) -> bool:
    return calc_gestation(reference, today)[0] > MAX_GESTATIONAL_WEEKS


# 산모가 입력한 주수·일수를 정합니다. 반환: (주수, 일수)
# - 주수를 입력했다면 입력값을 우선합니다. (일수를 비웠다면 0일)
# - 주수를 입력하지 않았다면 마지막 생리 시작일(기준일)로 자동 계산합니다.
def resolve_gestation(reference: datetime, weeks: int | None, days: int | None) -> tuple[int, int]:
    if weeks is None:
        return calc_gestation(reference)
    return weeks, days or 0


# 임신 0일째가 되는 날짜(실질 기준일)를 구합니다. 홈·의사 화면의 주수, 출산 예정일, 일정의 주차를 모두 이 날짜로 계산합니다.
# - 저장된 주수·일수가 있으면: "입력한 날(주수가 바뀐 수정일시, 없으면 생성일시) - 입력한 일수". 입력값이 그날부터 매일 늘어납니다.
# - 저장된 주수가 없는 기존 데이터는 마지막 생리 시작일(기준일)을 그대로 씁니다.
def effective_reference(pregnancy) -> date:
    reference = pregnancy.pregnancy_gestational_reference.astimezone(KST).date()
    weeks = getattr(pregnancy, "pregnancy_gestational_weeks", None)
    entry_at = getattr(pregnancy, "pregnancy_weeks_updated_at", None) or getattr(pregnancy, "pregnancy_created_at", None)
    if weeks is None or entry_at is None:
        return reference
    entered_days = weeks * 7 + (getattr(pregnancy, "pregnancy_gestational_days", None) or 0)
    return entry_at.astimezone(KST).date() - timedelta(days=entered_days)
