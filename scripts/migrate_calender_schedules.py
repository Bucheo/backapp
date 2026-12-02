"""캘린더 일정을 calender_schedules 테이블로 분리하고 기존 일정 데이터를 옮깁니다."""
import asyncio
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT / "src"))


async def main():
    import app.model
    from app.infrastructure.postgresql import Base
    from app.model.calender_model import CalenderSchedule
    engine = create_async_engine(os.environ["POSTGRESQL_DATABASE_URL"], echo=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(lambda conn: Base.metadata.create_all(conn, tables=[CalenderSchedule.__table__]))
            sql = (ROOT / "migrations/20261201_calender_schedules.sql").read_text(encoding="utf-8")
            for statement in sql.split("-- statement"):
                if statement.strip():
                    await connection.execute(text(statement))
        print("Calender schedule migration complete; existing schedules preserved.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
