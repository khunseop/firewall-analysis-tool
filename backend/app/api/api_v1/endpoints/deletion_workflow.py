# app/api/api_v1/endpoints/deletion_workflow.py
"""
정책 삭제 워크플로우 API 엔드포인트.

fpat policy_deletion_processor의 태스크들을 REST API로 노출합니다.
DB→Excel 변환은 services/deletion_workflow/export_service.py,
설정 연동은 config_bridge.py, 태스크 메타는 task_meta.py에 위임합니다.
"""

import asyncio
import os
import io
import logging
import zipfile
import datetime
from urllib.parse import quote
from typing import List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile, File, Form, Depends
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_user
from app.core.time_utils import get_kst_now
from app.db.session import get_db
from app.models.analysis import AnalysisTaskType
from app.models.user import User
from app import crud
from app.schemas.analysis import AnalysisTaskCreate
from app.services.deletion_workflow.core.workspace_runner import WorkspaceRunner
from app.services.deletion_workflow.task_meta import TASK_META
from app.services.deletion_workflow.tasks import run_pipeline_task
from app.services.deletion_workflow.export_service import (
    ExportDataError,
    build_device_export,
    build_redundancy_export,
)
from app.core.executors import IO_EXECUTOR
from app.services.deletion_workflow.config_bridge import DeletionWorkflowConfigError, load_config_dict


def _kst_now() -> datetime.datetime:
    return get_kst_now()


async def _schedule_pipeline_task(
    db: AsyncSession,
    background_tasks: BackgroundTasks,
    project_id: int,
    device_id: int,
    pipeline_task_id: int,
    current_user: User,
) -> int:
    """AnalysisTask(PENDING) 행을 동기적으로 생성하고 백그라운드 실행을 예약합니다.

    프론트가 즉시 analysis_task_id를 받아 폴링을 시작해야 하므로, PENDING 생성만
    엔드포인트에서 동기 처리하고 실제 실행은 run_pipeline_task로 위임한다.
    """
    task = await crud.analysis.create_analysis_task(
        db,
        obj_in=AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.DELETION_WORKFLOW,
            pipeline_task_id=pipeline_task_id,
            analysis_project_id=project_id,
            created_at=_kst_now(),
            requested_by_user_id=current_user.id,
            requested_by_username=current_user.username,
        ),
    )
    background_tasks.add_task(
        run_pipeline_task, task.id, project_id, pipeline_task_id,
        current_user.id, current_user.username,
    )
    return task.id

logger = logging.getLogger(__name__)
router = APIRouter()


def _content_disposition(filename: str) -> str:
    """RFC 5987 인코딩으로 Content-Disposition 헤더 값을 반환합니다 (한글 파일명 지원)."""
    ascii_name = filename.encode("ascii", "ignore").decode()
    encoded = quote(filename, safe="")
    return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded}'


def _make_zip_response(output_files: List[Tuple[str, bytes]], zip_name: str) -> StreamingResponse:
    """여러 (filename, bytes) 튜플을 ZIP으로 묶어 StreamingResponse를 반환합니다."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, content in output_files:
            zf.writestr(name, content)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type='application/zip',
        headers={"Content-Disposition": _content_disposition(zip_name)},
    )


def _xlsx_response(content: bytes, filename: str) -> Response:
    """xlsx 바이트를 다운로드 응답으로 반환합니다."""
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@router.get("/tasks")
async def list_tasks():
    """사용 가능한 태스크 목록과 각 태스크의 설명을 반환합니다."""
    return {
        "tasks": [
            {"id": tid, **meta}
            for tid, meta in TASK_META.items()
        ],
    }


@router.post("/tasks/{task_id}/execute")
async def execute_task(
    task_id: int,
    files: List[UploadFile] = File(...),
    vendor: str = Form(default=""),
    db: AsyncSession = Depends(get_db),
):
    """
    지정된 태스크를 실행합니다.

    - **task_id**: 1-14 사이의 태스크 번호
    - **files**: 입력 파일 목록 (태스크별 필요 파일 수 확인)
    - **vendor**: Tasks 6/7용 — 'paloalto' 또는 'secui' (기본값: 레지스트리 기본값 사용)

    반환: 단일 파일이면 xlsx 다운로드, 복수 파일이면 ZIP 다운로드
    """
    if task_id not in TASK_META:
        raise HTTPException(status_code=400, detail=f"유효하지 않은 태스크 번호: {task_id} (1-14)")

    meta = TASK_META[task_id]
    required = meta["input_count"]

    if len(files) < required:
        raise HTTPException(
            status_code=400,
            detail=f"Task {task_id}({meta['name']})는 파일 {required}개가 필요합니다. (받은 파일: {len(files)}개)"
        )

    # 파일 내용 읽기
    contents = []
    filenames = []
    for f in files[:required]:
        contents.append(await f.read())
        filenames.append(f.filename)

    # 추가 kwargs 구성
    extra_kwargs = {}
    if vendor:
        extra_kwargs["vendor"] = vendor

    # 동기 프로세서를 스레드에서 실행
    loop = asyncio.get_event_loop()
    try:
        config_dict = await load_config_dict(db)
    except DeletionWorkflowConfigError as e:
        raise HTTPException(status_code=409, detail=str(e))
    runner = WorkspaceRunner(config_dict=config_dict)
    try:
        output_files = await loop.run_in_executor(
            IO_EXECUTOR,
            lambda: runner.run_task(task_id, contents, filenames, **extra_kwargs)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        logger.exception(f"Task {task_id} 실행 중 예외: {e}")
        raise HTTPException(status_code=500, detail=f"Task {task_id} 실행 실패: {str(e)}")

    if not output_files:
        raise HTTPException(
            status_code=500,
            detail=f"Task {task_id} 실행 완료됐으나 출력 파일이 없습니다."
        )

    task_name = meta["name"]

    if len(output_files) == 1:
        # 단일 파일: xlsx 직접 반환
        name, content = output_files[0]
        ext = os.path.splitext(name)[1]
        media = (
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            if ext == '.xlsx' else 'application/octet-stream'
        )
        return Response(
            content=content,
            media_type=media,
            headers={"Content-Disposition": _content_disposition(name)},
        )

    # 복수 파일: ZIP 반환
    return _make_zip_response(output_files, f"task{task_id}_{task_name}.zip")


@router.post("/extract")
async def extract_device_data(
    device_id: int = Form(...),
    db: AsyncSession = Depends(get_db),
):
    """
    FAT DB에서 동기화된 데이터를 fpat 호환 Excel로 내보냅니다.

    - **device_id**: FAT에 등록된 장비 ID

    반환: policy, address, address_group, service, service_group, usage 시트가 포함된 xlsx
    """
    device = await crud.device.get_device(db=db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail=f"장비 ID {device_id}를 찾을 수 없습니다.")

    try:
        content, filename = await build_device_export(db, device)
    except ExportDataError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return _xlsx_response(content, filename)


@router.post("/projects/{project_id}/extract")
async def project_extract(
    project_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Task 0: FAT DB에서 데이터를 추출하여 프로젝트에 저장합니다.
    백그라운드로 실행되며, 진행 상태는 GET /analysis/tasks/{analysis_task_id}로 폴링합니다.
    """
    from app.crud import crud_analysis_project as dwcrud
    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")

    running = await crud.analysis.get_running_analysis_task_by_project(db, project_id)
    if running:
        raise HTTPException(
            status_code=409,
            detail=f"이미 {running.requested_by_username}님이 태스크 {running.pipeline_task_id}를 실행 중입니다.",
        )

    device = await crud.device.get_device(db=db, device_id=project.device_id)
    if not device:
        raise HTTPException(status_code=404, detail="장비를 찾을 수 없습니다.")

    analysis_task_id = await _schedule_pipeline_task(
        db, background_tasks, project_id, project.device_id, 0, current_user,
    )
    await db.commit()
    return {"ok": True, "task_id": 0, "analysis_task_id": analysis_task_id}


@router.post("/projects/{project_id}/tasks/{task_id}/upload")
async def upload_external_file(
    project_id: int,
    task_id: int,
    slot: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """외부 파일을 프로젝트에 저장합니다 (실행 없음)."""
    from app.crud import crud_analysis_project as dwcrud
    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")

    VALID_SLOTS = {"external_0", "external_1", "external_2", "output_0", "output_1", "output_2"}
    if slot not in VALID_SLOTS:
        raise HTTPException(status_code=400, detail=f"유효하지 않은 slot: {slot}")

    data = await file.read()
    await dwcrud.upsert_file(db, project_id=project_id, task_id=task_id, slot=slot,
                             filename=file.filename, data=data)
    # 완료된 프로젝트에서 파일을 교체하면 결과가 갱신되므로
    # 완료 상태를 해제해 다시 완료 처리(결과 저장)할 수 있게 한다.
    if project.status == "completed":
        await dwcrud.update_project_status(db, project, "running")
    await db.commit()
    return {"ok": True, "filename": file.filename, "task_id": task_id, "slot": slot}


@router.post("/projects/{project_id}/tasks/{task_id}/run")
async def run_project_task(
    project_id: int,
    task_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    프로젝트 내에서 태스크를 백그라운드로 실행합니다.
    입력 파일은 프로젝트 파일에서 자동으로 resolve됩니다.
    외부 파일이 필요한 태스크는 먼저 /upload로 파일을 저장해야 합니다.
    진행 상태는 반환된 analysis_task_id로 GET /analysis/tasks/{id}를 폴링해 확인합니다.
    """
    from app.crud import crud_analysis_project as dwcrud

    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")

    if task_id != 3 and task_id not in TASK_META:
        raise HTTPException(status_code=400, detail=f"유효하지 않은 태스크 번호: {task_id}")

    running = await crud.analysis.get_running_analysis_task_by_project(db, project_id)
    if running:
        raise HTTPException(
            status_code=409,
            detail=f"이미 {running.requested_by_username}님이 태스크 {running.pipeline_task_id}를 실행 중입니다.",
        )

    analysis_task_id = await _schedule_pipeline_task(
        db, background_tasks, project_id, project.device_id, task_id, current_user,
    )
    await db.commit()
    return {"ok": True, "task_id": task_id, "analysis_task_id": analysis_task_id}


class AutoRunRequest(BaseModel):
    from_task_id: Optional[int] = None


@router.post("/projects/{project_id}/auto-run")
async def start_auto_run(
    project_id: int,
    body: AutoRunRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """남은 단계를 서버에서 차례로 실행한다(화면을 닫아도 계속). 상태는 프로젝트 상세의 auto_run."""
    from app.crud import crud_analysis_project as dwcrud
    from app.services.deletion_workflow import auto_run

    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")
    running = await crud.analysis.get_running_analysis_task_by_project(db, project_id)
    if running:
        raise HTTPException(
            status_code=409,
            detail=f"이미 {running.requested_by_username}님이 태스크 {running.pipeline_task_id}를 실행 중입니다.",
        )
    try:
        auto_run.begin(project_id, current_user.username)
    except auto_run.AutoRunAlreadyActive:
        state = auto_run.get_state(project_id) or {}
        raise HTTPException(status_code=409, detail=f"이미 {state.get('started_by') or '다른 사용자'}님이 자동실행 중입니다.")
    background_tasks.add_task(auto_run.run_auto, project_id, body.from_task_id, current_user.id, current_user.username)
    return {"ok": True}


@router.post("/projects/{project_id}/auto-run/stop")
async def stop_auto_run(project_id: int, current_user: User = Depends(get_current_user)):
    """자동실행을 지금 단계가 끝난 뒤 멈춘다."""
    from app.services.deletion_workflow import auto_run
    return {"ok": auto_run.request_stop(project_id)}


@router.get("/projects/{project_id}/tasks/{task_id}/download")
async def download_task_file(
    project_id: int,
    task_id: int,
    slot: str = "output_0",
    db: AsyncSession = Depends(get_db),
):
    """저장된 태스크 파일을 다운로드합니다."""
    from app.crud import crud_analysis_project as dwcrud
    f = await dwcrud.get_file(db, project_id=project_id, task_id=task_id, slot=slot)
    if not f:
        raise HTTPException(status_code=404, detail=f"파일을 찾을 수 없습니다: task {task_id} / {slot}")

    ext = os.path.splitext(f.filename)[1].lower()
    if ext == ".xlsx":
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif ext == ".csv":
        media = "text/csv"
    else:
        media = "application/octet-stream"

    return Response(
        content=f.file_data,
        media_type=media,
        headers={"Content-Disposition": _content_disposition(f.filename)},
    )


@router.post("/projects/{project_id}/reset-outputs")
async def reset_project_outputs(
    project_id: int,
    db: AsyncSession = Depends(get_db),
):
    """모든 태스크 output 파일 삭제 (external 파일은 유지)."""
    from app.crud import crud_analysis_project as dwcrud
    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")
    deleted = await dwcrud.clear_output_files(db, project_id)
    await db.commit()
    return {"ok": True, "deleted": deleted}


@router.post("/projects/{project_id}/reset-all")
async def reset_all_project_files(
    project_id: int,
    db: AsyncSession = Depends(get_db),
):
    """모든 파일 삭제 (output + external) 및 완료 상태 해제."""
    from app.crud import crud_analysis_project as dwcrud
    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")
    deleted = await dwcrud.clear_all_files(db, project_id)
    if project.status == "completed":
        await dwcrud.update_project_status(db, project, "draft")
    await db.commit()
    return {"ok": True, "deleted": deleted}


class ClearOutputsPayload(BaseModel):
    task_ids: List[int]


@router.post("/projects/{project_id}/clear-outputs")
async def clear_project_outputs(
    project_id: int,
    payload: ClearOutputsPayload,
    db: AsyncSession = Depends(get_db),
):
    """지정한 태스크들의 output 파일 삭제."""
    from app.crud import crud_analysis_project as dwcrud
    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")
    deleted = await dwcrud.clear_output_files(db, project_id, task_ids=payload.task_ids)
    await db.commit()
    return {"ok": True, "deleted": deleted}


@router.post("/projects/{project_id}/complete")
async def complete_project(
    project_id: int,
    db: AsyncSession = Depends(get_db),
):
    """프로젝트를 완료 처리하고 최종 결과파일을 ZIP으로 반환합니다.

    수집 파일:
    - 마지막 정책파일 및 공지대상 공지파일: Task 18(공지대상분류) → 17 → 16 → 13 우선순위, 해당 태스크의 모든 output 슬롯
    - 중복정책 정리/공지/삭제: Task 15(예외처리 후) 우선, 없으면 Task 14
    - 자동연장예외파일: Task 19 (있으면 포함)
    """
    from app.crud import crud_analysis_project as dwcrud

    project = await dwcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")

    files_map = await dwcrud.get_project_files(db, project_id)

    output_files: List[Tuple[str, bytes]] = []

    # 마지막 정책파일 + 공지대상 공지파일 (Task 18 → 17 → 16 → 13, 해당 태스크의 모든 output 슬롯)
    for tid in (18, 17, 16, 13):
        idx = 0
        found = False
        while True:
            f = files_map.get((tid, f"output_{idx}"))
            if not f:
                break
            output_files.append((f.filename, f.file_data))
            found = True
            idx += 1
        if found:
            break

    # 중복정책 정리/공지/삭제: Task 15(예외처리 후) 우선, 없으면 Task 14
    dup_task = 15 if any(files_map.get((15, s)) for s in ("output_0", "output_1", "output_2")) else 14
    for slot in ("output_0", "output_1", "output_2"):
        f = files_map.get((dup_task, slot))
        if f:
            output_files.append((f.filename, f.file_data))

    # 자동연장예외파일: Task 19 (있으면 포함)
    idx = 0
    while True:
        f = files_map.get((19, f"output_{idx}"))
        if not f:
            break
        output_files.append((f.filename, f.file_data))
        idx += 1

    if not output_files:
        raise HTTPException(
            status_code=422,
            detail="완료에 필요한 결과파일이 없습니다. Task 14(중복정책분류) 또는 Task 18(공지대상분류)를 먼저 실행하세요."
        )

    today = datetime.date.today().strftime("%Y-%m-%d")
    zip_name = f"{today}_{project.name}_완료결과.zip"

    await dwcrud.update_project_status(db, project, "completed")
    await db.commit()

    return _make_zip_response(output_files, zip_name)


# ─────────────────────────────────────────────────────────────────────────────
# 기존 레거시 엔드포인트 (하위 호환)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/redundancy-export/{device_id}")
async def export_redundancy(
    device_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    FAT DB의 중복 분석 결과를 fpat 호환 Excel로 내보냅니다.

    fpat Task 8(중복정책분류) 입력 파일로 사용 가능한 형식:
    No, Type(Upper/Lower), Seq, Rule Name, Enable, Action, ...
    """
    device = await crud.device.get_device(db=db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail=f"장비 ID {device_id}를 찾을 수 없습니다.")

    try:
        content, filename = await build_redundancy_export(db, device_id, device)
    except ExportDataError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return _xlsx_response(content, filename)
