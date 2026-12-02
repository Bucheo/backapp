ALTER TABLE calender_schedules ADD COLUMN IF NOT EXISTS calender_schedule_title TEXT NOT NULL DEFAULT '일정';
-- statement
-- 기존 calenders의 일정 컬럼을 calender_schedules로 옮기고, 같은 임신·같은 날짜(KST)의 캘린더 행은 하나로 합칩니다.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'calenders' AND column_name = 'calender_push') THEN
        INSERT INTO calender_schedules (calender_id, calender_schedule_time, calender_schedule_title, calender_schedule_memo, calender_place, calender_push)
        SELECT k.keep_id, c.calender_date, COALESCE(NULLIF(LEFT(c.calender_memo, 30), ''), '일정'), c.calender_memo, c.calender_place, c.calender_push
        FROM calenders c
        JOIN (
            SELECT id, MIN(id) OVER (PARTITION BY pregnancy_id, CAST(calender_date AT TIME ZONE 'Asia/Seoul' AS date)) AS keep_id
            FROM calenders
        ) k ON k.id = c.id;
        DELETE FROM calenders WHERE id NOT IN (SELECT calender_id FROM calender_schedules);
        UPDATE calenders SET calender_date = CAST(calender_date AT TIME ZONE 'Asia/Seoul' AS date) AT TIME ZONE 'Asia/Seoul';
    END IF;
END $$;
-- statement
ALTER TABLE calenders
    DROP COLUMN IF EXISTS calender_memo,
    DROP COLUMN IF EXISTS calender_type,
    DROP COLUMN IF EXISTS calender_place,
    DROP COLUMN IF EXISTS calender_push;
-- statement
CREATE UNIQUE INDEX IF NOT EXISTS uq_calender_pregnancy_date ON calenders (pregnancy_id, calender_date);
-- statement
CREATE INDEX IF NOT EXISTS ix_calender_schedule_calender ON calender_schedules (calender_id);
