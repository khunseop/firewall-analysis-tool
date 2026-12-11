
import datetime
from typing import Any, List, Optional

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud, schemas
from app.core.auth import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.services.analysis.tasks import (
    run_redundancy_analysis_task,
    run_unused_analysis_task,
    run_impact_analysis_task,
    run_unreferenced_objects_analysis_task,
    run_risky_ports_analysis_task,
    run_over_permissive_analysis_task,
    run_unused_ng_policy_analysis_task,
    run_policy_expiry_analysis_task,
    run_duplicate_objects_analysis_task,
)

router = APIRouter()


class CheckReportRequest(BaseModel):
    """비우면 전체 장비."""
    device_ids: List[int] = []


@router.post("/report")
async def download_check_report(req: CheckReportRequest, db: AsyncSession = Depends(get_db)):
    """정기 점검 보고서(엑셀): 장비마다 분석별 마지막 성공 결과를 모은다 — 분석을 다시 돌리지 않는다."""
    from app.models.device import Device
    from app.services.check_report import build_check_report

    ids = req.device_ids or list((await db.execute(select(Device.id))).scalars().all())
    if not ids:
        raise HTTPException(status_code=400, detail="등록된 장비가 없습니다.")
    content = await build_check_report(db, ids)
    name = quote(f"방화벽_점검보고서_{datetime.datetime.now():%Y%m%d}.xlsx", safe="")
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
    )


_TASK_TYPE_LABELS = {
    "redundancy": "중복 정책",
    "unused": "미사용 정책",
    "impact": "정책 이동 영향",
    "unreferenced_objects": "미참조 오브젝트",
    "risky_ports": "위험 포트",
    "over_permissive": "과허용 정책",
    "deletion_workflow": "삭제 워크플로우",
    "unused_ng_policy": "미사용 NG 정책",
    "policy_expiry": "만료 정책",
    "duplicate_objects": "중복 객체",
}


def running_conflict_detail(task) -> str:
    """같은 장비에서 이미 분석이 돌고 있을 때의 409 안내 — 누가 어떤 분석을 언제 시작했는지."""
    task_type = getattr(task.task_type, "value", task.task_type)
    label = _TASK_TYPE_LABELS.get(task_type, str(task_type))
    who = f"{task.requested_by_username}님이 실행한 " if task.requested_by_username else ""
    since = f"({task.started_at:%H:%M} 시작) " if task.started_at else ""
    return f"이 장비에서 {who}{label} 분석이 진행 중입니다 {since}— 장비당 한 번에 하나의 분석만 실행됩니다. 끝난 뒤 다시 실행하세요."

@router.post("/redundancy/{device_id}", response_model=schemas.Msg)
async def start_redundancy_analysis(
    device_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    지정된 장비에 대한 중복 정책 분석을 시작합니다.
    """
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))

    background_tasks.add_task(run_redundancy_analysis_task, device_id, current_user.id, current_user.username)

    return {"msg": "Redundancy analysis has been started in the background."}

@router.get("/{device_id}/status", response_model=schemas.AnalysisTask)
async def get_analysis_status(
    device_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    지정된 장비의 가장 최근 분석 작업 상태를 조회합니다.
    """
    task = await crud.analysis.get_latest_analysis_task_by_device(db, device_id=device_id)
    if not task:
        raise HTTPException(status_code=404, detail="No analysis task found for this device.")
    return task

@router.get("/redundancy/{task_id}/results", response_model=List[schemas.RedundancyPolicySet])
async def get_redundancy_analysis_results(
    task_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    완료된 중복 정책 분석 작업의 결과를 조회합니다.
    """
    task = await crud.analysis.get_analysis_task(db, task_id=task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Analysis task not found.")

    results = await crud.analysis.get_redundancy_policy_sets_by_task(db, task_id=task_id)
    return results

@router.get("/{device_id}/redundancy/latest-result", response_model=schemas.AnalysisResult)
async def get_latest_redundancy_analysis_result(
    device_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    지정된 장비의 가장 최근 중복 정책 분석 결과를 조회합니다.
    """
    result = await crud.analysis.get_analysis_result_by_device_and_type(
        db, device_id=device_id, analysis_type="redundancy"
    )
    if not result:
        raise HTTPException(status_code=404, detail="Redundancy analysis result not found.")
    return result

@router.get("/{device_id}/latest-result", response_model=schemas.AnalysisResult)
async def read_latest_analysis_result(
    device_id: int,
    analysis_type: str,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    특정 장비와 분석 유형에 대한 가장 최근의 분석 결과를 가져옵니다.
    """
    result = await crud.analysis.get_analysis_result_by_device_and_type(
        db, device_id=device_id, analysis_type=analysis_type
    )
    if not result:
        raise HTTPException(
            status_code=404,
            detail="해당 장비와 분석 유형에 대한 분석 결과가 없습니다.",
        )
    return result

@router.get("/tasks", response_model=schemas.AnalysisTaskListResponse)
async def list_analysis_tasks(
    device_id: Optional[int] = None,
    analysis_type: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    분석 실행 이력을 게시판 형태로 조회합니다 (장비명 검색, 유형/상태 필터, 페이지네이션 지원).
    """
    tasks, total = await crud.analysis.list_analysis_tasks_paginated(
        db, device_id=device_id, task_type=analysis_type, task_status=status,
        search=search, page=page, page_size=page_size,
    )
    items = [
        schemas.AnalysisTaskListItem(
            id=t.id,
            device_id=t.device_id,
            device_name=t.device.name if t.device else str(t.device_id),
            device_ip=t.device.ip_address if t.device else "",
            task_type=t.task_type,
            task_status=t.task_status,
            created_at=t.created_at,
            started_at=t.started_at,
            completed_at=t.completed_at,
            error_message=t.error_message,
            requested_by_username=t.requested_by_username,
            params=t.params,
            result_count=t.result_count,
        )
        for t in tasks
    ]
    return schemas.AnalysisTaskListResponse(items=items, total=total)

@router.get("/tasks/{task_id}", response_model=schemas.AnalysisTask)
async def get_analysis_task_detail(
    task_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    게시판 목록에서 선택한 특정 분석 실행(task)의 상태를 조회합니다.
    """
    task = await crud.analysis.get_analysis_task(db, task_id=task_id)
    if not task:
        raise HTTPException(status_code=404, detail="분석 작업을 찾을 수 없습니다.")
    return task

@router.get("/tasks/{task_id}/result", response_model=schemas.AnalysisResult)
async def get_analysis_task_result(
    task_id: int,
    db: AsyncSession = Depends(get_db),
) -> Any:
    """
    특정 분석 실행(task)에 연결된 결과 데이터를 조회합니다.
    """
    result = await crud.analysis.get_analysis_result_by_task_id(db, task_id=task_id)
    if not result:
        raise HTTPException(status_code=404, detail="해당 작업에 대한 분석 결과가 없습니다.")
    return result

@router.delete("/tasks/{task_id}", response_model=schemas.Msg)
async def delete_analysis_task(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    분석 작업과 연관된 결과를 삭제합니다.
    """
    task = await crud.analysis.get_analysis_task(db, task_id=task_id)
    if not task:
        raise HTTPException(status_code=404, detail="분석 작업을 찾을 수 없습니다.")
    if task.task_status == "in_progress":
        raise HTTPException(status_code=409, detail="진행 중인 분석 작업은 삭제할 수 없습니다.")

    await crud.analysis.delete_analysis_task(db, db_obj=task)
    return {"msg": "분석 작업이 삭제되었습니다."}

@router.post("/unused/{device_id}", response_model=schemas.Msg)
async def start_unused_analysis(
    device_id: int,
    days: int = 90,
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    지정된 장비에 대한 미사용 정책 분석을 시작합니다.
    """
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))

    background_tasks.add_task(run_unused_analysis_task, device_id, days, current_user.id, current_user.username)

    return {"msg": f"Unused policy analysis has been started in the background (기준: {days}일)."}

@router.post("/impact/{device_id}", response_model=schemas.Msg)
async def start_impact_analysis(
    device_id: int,
    target_policy_id: List[int] = Query(..., description="분석할 대상 정책 ID 목록"),
    reference_policy_id: Optional[int] = Query(None, description="이동 기준 정책 ID (미입력 시 맨 아래로 이동)"),
    move_direction: Optional[str] = Query(None, description="이동 방향 (above/below)"),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    정책 위치 이동 시정책이동 영향분석을 시작합니다.
    여러 정책을 동시에 분석할 수 있습니다.
    """
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    if not target_policy_id or len(target_policy_id) == 0:
        raise HTTPException(status_code=400, detail="At least one target policy ID is required")

    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))

    background_tasks.add_task(
        run_impact_analysis_task, device_id, target_policy_id, reference_policy_id, move_direction,
        current_user.id, current_user.username,
    )

    return {"msg": f"Impact analysis has been started in the background for {len(target_policy_id)} policy(ies)."}

@router.post("/unreferenced-objects/{device_id}", response_model=schemas.Msg)
async def start_unreferenced_objects_analysis(
    device_id: int,
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    지정된 장비에 대한 미참조 객체 분석을 시작합니다.
    """
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))

    background_tasks.add_task(run_unreferenced_objects_analysis_task, device_id, current_user.id, current_user.username)

    return {"msg": "Unreferenced objects analysis has been started in the background."}

@router.post("/risky-ports/{device_id}", response_model=schemas.Msg)
async def start_risky_ports_analysis(
    device_id: int,
    target_policy_id: Optional[List[int]] = Query(None),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    지정된 장비에 대한 위험 포트 정책 분석을 시작합니다.
    target_policy_id가 제공되면 해당 정책들만 분석하고, 없으면 모든 정책을 분석합니다.
    """
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))

    background_tasks.add_task(
        run_risky_ports_analysis_task, device_id, target_policy_id, current_user.id, current_user.username
    )

    return {"msg": "Risky ports analysis has been started in the background."}

@router.post("/over-permissive/{device_id}", response_model=schemas.Msg)
async def start_over_permissive_analysis(
    device_id: int,
    target_policy_id: Optional[List[int]] = Query(None),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    지정된 장비에 대한 과허용정책 분석을 시작합니다.
    target_policy_id가 제공되면 해당 정책들만 분석하고, 없으면 모든 정책을 분석합니다.
    """
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))

    background_tasks.add_task(
        run_over_permissive_analysis_task, device_id, target_policy_id, current_user.id, current_user.username
    )

    return {"msg": "Over-permissive policy analysis has been started in the background."}

async def _start_checked(db, device_id: int):
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))


@router.post("/policy-expiry/{device_id}", response_model=schemas.Msg)
async def start_policy_expiry_analysis(
    device_id: int,
    days: int = 30,
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """설명에 적힌 만료일이 지났거나 days일 안에 지나는 정책을 찾습니다."""
    await _start_checked(db, device_id)
    background_tasks.add_task(run_policy_expiry_analysis_task, device_id, days, current_user.id, current_user.username)
    return {"msg": f"만료 정책 분석을 시작했습니다 (기준: {days}일)."}


@router.post("/duplicate-objects/{device_id}", response_model=schemas.Msg)
async def start_duplicate_objects_analysis(
    device_id: int,
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """값은 같은데 이름만 다른 객체를 찾습니다."""
    await _start_checked(db, device_id)
    background_tasks.add_task(run_duplicate_objects_analysis_task, device_id, current_user.id, current_user.username)
    return {"msg": "중복 객체 분석을 시작했습니다."}


@router.post("/unused-ng-policy/{device_id}", response_model=schemas.Msg)
async def start_unused_ng_policy_analysis(
    device_id: int,
    reference_date: Optional[datetime.date] = None,
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    지정된 장비에 대한 미사용 NG 정책 분석을 시작합니다.
    reference_date 미지정 시 실행 시점(오늘)을 경과일 계산 기준으로 사용합니다.
    """
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")

    running_task = await crud.analysis.get_running_analysis_task(db, device_id=device_id)
    if running_task:
        raise HTTPException(status_code=409, detail=running_conflict_detail(running_task))

    background_tasks.add_task(
        run_unused_ng_policy_analysis_task, device_id, reference_date, current_user.id, current_user.username
    )

    return {"msg": "Unused NG policy analysis has been started in the background."}
