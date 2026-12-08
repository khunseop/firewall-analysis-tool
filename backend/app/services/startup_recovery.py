"""서버 기동 시, 이전 프로세스가 끝내지 못한 동기화·분석 상태를 정리한다.

동기화·분석은 서버 프로세스 안의 백그라운드 태스크로 돌기 때문에, 도중에 서버가 내려가면
DB 상태가 pending/in_progress에 그대로 멈춘다. 장비는 이 상태면 재동기화가 409로 막히고,
분석 태스크는 영원히 "진행 중"으로 보인다. 기동 시점에는 실행 중인 작업이 있을 수 없으므로
남아 있는 진행 상태는 모두 중단된 것으로 보고 failure로 바꾼다.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.analysis import AnalysisTask, AnalysisTaskStatus
from app.models.device import Device

INTERRUPTED_MESSAGE = "서버가 재시작되어 작업이 중단되었습니다. 다시 실행해주세요."
_ACTIVE = ("pending", "in_progress")


async def recover_interrupted_work(db: AsyncSession) -> dict:
    """멈춘 장비 동기화 상태와 분석 태스크를 failure로 바꾸고, 정리한 건수를 돌려준다."""
    now = datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)

    devices = (await db.execute(select(Device).where(Device.last_sync_status.in_(_ACTIVE)))).scalars().all()
    for device in devices:
        device.last_sync_status = "failure"
        device.last_sync_step = INTERRUPTED_MESSAGE

    tasks = (await db.execute(
        select(AnalysisTask).where(AnalysisTask.task_status.in_([AnalysisTaskStatus.PENDING, AnalysisTaskStatus.IN_PROGRESS]))
    )).scalars().all()
    for task in tasks:
        task.task_status = AnalysisTaskStatus.FAILURE
        task.error_message = INTERRUPTED_MESSAGE
        task.completed_at = now

    if devices or tasks:
        await db.commit()
    return {"devices": len(devices), "analysis_tasks": len(tasks)}
