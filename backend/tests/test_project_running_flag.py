"""분석 프로젝트 목록: '열려 있음(status=running)'과 '지금 단계가 실행 중'을 구분해 돌려준다."""
import asyncio
import datetime

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints.analysis_projects import list_projects
from app.crud import crud_analysis_project as apcrud
from app.db.session import Base
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.device import Device


def test_list_projects_reports_whether_a_step_is_actually_running():
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.commit()
                idle = await apcrud.create_project(db, "deletion_workflow", 1, "열림만")
                busy = await apcrud.create_project(db, "deletion_workflow", 1, "실행 중")
                for p in (idle, busy):
                    await apcrud.update_project_status(db, p, "running")
                db.add(AnalysisTask(device_id=1, task_type=AnalysisTaskType.DELETION_WORKFLOW,
                                    task_status=AnalysisTaskStatus.IN_PROGRESS, created_at=datetime.datetime.now(),
                                    analysis_project_id=busy.id))
                db.add(AnalysisTask(device_id=1, task_type=AnalysisTaskType.DELETION_WORKFLOW,
                                    task_status=AnalysisTaskStatus.SUCCESS, created_at=datetime.datetime.now(),
                                    analysis_project_id=idle.id))
                await db.commit()
                rows = await list_projects(module_type="deletion_workflow", device_id=None, db=db)
                return {r["name"]: r["has_running_task"] for r in rows}
        finally:
            await engine.dispose()

    assert asyncio.run(main()) == {"열림만": False, "실행 중": True}
