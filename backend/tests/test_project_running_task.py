"""다른 사용자·새로고침한 화면에서도 삭제 워크플로우 진행 중 단계를 알 수 있도록
프로젝트 상세가 실행 중 태스크 정보를 내려주는지 확인한다."""
import asyncio
from datetime import datetime

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints.analysis_projects import get_project
from app.db.session import Base
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.analysis_project import AnalysisProject
from app.models.device import Device


def _detail(task_status):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                db.add(AnalysisProject(id=1, module_type="deletion_workflow", device_id=1, name="p"))
                await db.flush()
                if task_status is not None:
                    db.add(AnalysisTask(device_id=1, task_type=AnalysisTaskType.DELETION_WORKFLOW,
                                        task_status=task_status, created_at=datetime(2026, 1, 1),
                                        started_at=datetime(2026, 1, 1, 9, 30), analysis_project_id=1,
                                        pipeline_task_id=7, requested_by_username="kim"))
                await db.commit()
                return await get_project(1, db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_project_detail_reports_running_pipeline_task():
    running = _detail(AnalysisTaskStatus.IN_PROGRESS)["running_task"]
    assert running["pipeline_task_id"] == 7
    assert running["requested_by_username"] == "kim"
    assert running["started_at"] == "2026-01-01T09:30:00"
    assert isinstance(running["analysis_task_id"], int)


def test_project_detail_without_running_task():
    assert _detail(AnalysisTaskStatus.SUCCESS)["running_task"] is None
    assert _detail(None)["running_task"] is None
