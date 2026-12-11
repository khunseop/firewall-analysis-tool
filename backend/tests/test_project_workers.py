"""분석 프로젝트 목록: 누가 시작했고 마지막으로 누가 언제 작업했는지 실행 이력에서 알려 준다
(공동 작업 시 '이 프로젝트 누구 거지?'를 화면에서 바로 알 수 있게)."""
import asyncio
import datetime

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints.analysis_projects import list_projects
from app.crud import crud_analysis_project as apcrud
from app.db.session import Base
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.device import Device


def test_list_projects_reports_starter_and_last_worker():
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.commit()
                worked = await apcrud.create_project(db, "deletion_workflow", 1, "공동")
                await apcrud.create_project(db, "deletion_workflow", 1, "새것")
                t0 = datetime.datetime(2026, 12, 1, 9, 0)
                for minutes, who in ((0, "kim"), (30, "lee"), (10, "park")):
                    db.add(AnalysisTask(device_id=1, task_type=AnalysisTaskType.DELETION_WORKFLOW,
                                        task_status=AnalysisTaskStatus.SUCCESS, analysis_project_id=worked.id,
                                        created_at=t0 + datetime.timedelta(minutes=minutes), requested_by_username=who))
                await db.commit()
                rows = await list_projects(module_type="deletion_workflow", device_id=None, db=db)
                return {r["name"]: (r["started_by"], r["last_worker"], r["last_worked_at"]) for r in rows}
        finally:
            await engine.dispose()

    assert asyncio.run(main()) == {
        "공동": ("kim", "lee", "2026-12-01T09:30:00"),
        "새것": (None, None, None),
    }
