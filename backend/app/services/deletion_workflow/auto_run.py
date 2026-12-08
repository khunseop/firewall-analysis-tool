"""삭제 워크플로우 자동실행 — 서버에서 단계를 차례로 이어서 실행한다.

예전에는 자동실행을 시작한 브라우저가 단계마다 다음 실행을 요청했기 때문에, 그 화면을 닫거나
새로고침하면 지금 단계까지만 끝나고 멈췄다. 이제 서버 백그라운드 태스크가 끝까지(또는 업로드가
필요한 단계·실패·중지 요청까지) 이어서 실행하고, 상태는 프로젝트 상세(auto_run)로 모든 화면에 보인다.

Task 0(데이터 추출)은 동기화 여부를 사용자에게 묻는 대화가 필요해 화면에서 실행한 뒤 이 자동실행을 시작한다.
상태는 프로세스 메모리에만 둔다 — 서버가 재시작되면 실행 중 단계는 startup_recovery가 실패로 정리하고,
자동실행은 사용자가 다시 시작한다.
"""
import logging
from typing import Optional

from app import crud
from app.core.time_utils import get_kst_now
from app.crud import crud_analysis_project as dwcrud
from app.db.session import SessionLocal
from app.models.analysis import AnalysisTaskStatus, AnalysisTaskType
from app.schemas.analysis import AnalysisTaskCreate

logger = logging.getLogger(__name__)

# 프론트 deletion-workflow/taskMeta.ts의 EXECUTION_ORDER와 같아야 한다 (Task 0은 화면에서 실행)
EXECUTION_ORDER = [2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19]
# 이 파일이 없으면 자동실행을 멈추고 업로드를 기다린다
REQUIRED_UPLOADS = {7: "external_1"}   # GSAMS 신청정보 Excel
# 이 파일이 없으면 단계를 건너뛴다 (다음 단계가 앞 단계 결과를 그대로 사용)
SKIP_WITHOUT_UPLOAD = {5: "external_1"}  # MIS ID CSV

# 벤더별 예외처리(10)는 SECUI 장비면 11번으로 결과가 저장된다
DONE_ALIASES = {10: (10, 11)}

_states: dict[int, dict] = {}


class AutoRunAlreadyActive(Exception):
    pass


def get_state(project_id: int) -> Optional[dict]:
    return _states.get(project_id)


def begin(project_id: int, username: Optional[str]) -> dict:
    """자동실행 시작을 표시한다. 이미 돌고 있으면 AutoRunAlreadyActive."""
    current = _states.get(project_id)
    if current and current.get("active"):
        raise AutoRunAlreadyActive()
    state = {
        "active": True, "started_by": username, "stop_requested": False, "stopped": False,
        "blocked_task_id": None, "failed_task_id": None, "error": None,
    }
    _states[project_id] = state
    return state


def request_stop(project_id: int) -> bool:
    state = _states.get(project_id)
    if not state or not state.get("active"):
        return False
    state["stop_requested"] = True
    return True


async def _project_files(project_id: int) -> set:
    async with SessionLocal() as db:
        return set((await dwcrud.get_project_files(db, project_id)).keys())


async def _run_step(project_id: int, task_id: int, user_id: Optional[int], username: Optional[str]) -> Optional[str]:
    """단계 하나를 실행하고 끝날 때까지 기다린다. 실패하면 오류 문구, 성공하면 None."""
    from app.services.deletion_workflow.tasks import run_pipeline_task

    async with SessionLocal() as db:
        project = await dwcrud.get_project(db, project_id)
        if not project:
            return "프로젝트를 찾을 수 없습니다."
        running = await crud.analysis.get_running_analysis_task_by_project(db, project_id)
        if running:
            return f"{running.requested_by_username or '다른 사용자'}님이 태스크 {running.pipeline_task_id}를 실행 중입니다."
        task = await crud.analysis.create_analysis_task(
            db,
            obj_in=AnalysisTaskCreate(
                device_id=project.device_id,
                task_type=AnalysisTaskType.DELETION_WORKFLOW,
                pipeline_task_id=task_id,
                analysis_project_id=project_id,
                created_at=get_kst_now(),
                requested_by_user_id=user_id,
                requested_by_username=username,
            ),
        )
        await db.commit()
        analysis_task_id = task.id

    await run_pipeline_task(analysis_task_id, project_id, task_id, user_id, username)

    async with SessionLocal() as db:
        task = await crud.analysis.get_analysis_task(db, analysis_task_id)
        if task is None or task.task_status != AnalysisTaskStatus.SUCCESS:
            return (task.error_message if task else None) or f"태스크 {task_id} 실행 실패"
    return None


async def run_auto(project_id: int, from_task_id: Optional[int], user_id: Optional[int], username: Optional[str]) -> None:
    """from_task_id(없으면 처음)부터 남은 단계를 차례로 실행한다. 완료된 단계는 건너뛴다."""
    state = _states.get(project_id)
    if not state or not state.get("active"):
        state = begin(project_id, username)

    start = EXECUTION_ORDER.index(from_task_id) if from_task_id in EXECUTION_ORDER else 0
    try:
        for task_id in EXECUTION_ORDER[start:]:
            if state["stop_requested"]:
                state["stopped"] = True
                break
            files = await _project_files(project_id)
            done_ids = DONE_ALIASES.get(task_id, (task_id,))
            if any(t in done_ids and s.startswith("output_") for t, s in files):
                continue
            slot = REQUIRED_UPLOADS.get(task_id)
            if slot and (task_id, slot) not in files:
                state["blocked_task_id"] = task_id
                break
            slot = SKIP_WITHOUT_UPLOAD.get(task_id)
            if slot and (task_id, slot) not in files:
                continue
            error = await _run_step(project_id, task_id, user_id, username)
            if error:
                state["error"], state["failed_task_id"] = error, task_id
                break
    except Exception as e:  # 예기치 못한 오류도 화면에 보이게 남긴다
        logger.exception(f"삭제 워크플로우 자동실행 오류. Project ID: {project_id}")
        state["error"] = str(e) or e.__class__.__name__
    finally:
        state["active"] = False
