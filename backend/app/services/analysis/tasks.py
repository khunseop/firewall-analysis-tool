
"""
보안 정책 및 객체 분석 작업을 관리하고 실행하는 오케스트레이션 모듈입니다.

각 분석 유형별로 독립된 비동기 작업(Task)을 생성하고, 실제 분석 엔진을 호출한 뒤 
그 결과를 DB의 analysis_results 테이블에 JSON 형식으로 저장하며 작업 상태를 업데이트합니다.
"""

import asyncio
import logging
from datetime import date
from typing import List, Optional
from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import get_kst_now

from app import crud
from app.db.session import SessionLocal
from app.schemas.analysis import AnalysisTaskCreate, AnalysisTaskUpdate, AnalysisResultCreate
from app.models.analysis import AnalysisTaskType
from app.services.audit_log import log_activity
from .redundancy import RedundancyAnalyzer
from .unused import UnusedPolicyAnalyzer
from .impact import ImpactAnalyzer
from .unreferenced_objects import UnreferencedObjectsAnalyzer
from .risky_ports import RiskyPortsAnalyzer
from .over_permissive import OverPermissiveAnalyzer
from .unused_ng_policy import UnusedNgPolicyAnalyzer
from .policy_expiry import PolicyExpiryAnalyzer
from .duplicate_objects import DuplicateObjectsAnalyzer

logger = logging.getLogger(__name__)

# 분석 작업이 같은 장비에서 중복 실행되지 않도록 보장하는 장비별 비동기 락.
# 전역 단일 락이었을 때는 서로 다른 장비에 대한 분석 요청도 하나가 조용히 드롭되는 문제가 있었음.
_device_analysis_locks: dict[int, asyncio.Lock] = {}


def _get_device_analysis_lock(device_id: int) -> asyncio.Lock:
    return _device_analysis_locks.setdefault(device_id, asyncio.Lock())


async def _stored_result_count(db: AsyncSession, task_id: int, task_type: AnalysisTaskType) -> int:
    """저장된 분석 결과에서 이력 목록에 보여줄 "결과 건수"를 계산한다.

    결과가 아예 저장되지 않은 실행(탐지 0건)은 0이다. 프론트 모듈의 요약 문구와 같은 기준을 쓴다:
    중복 정책은 "세트 수", 영향도 분석은 "이동 대상 수", 그 외는 결과 행 수.
    """
    stored = await crud.analysis.get_analysis_result_by_task_id(db, task_id=task_id)
    data = stored.result_data if stored else None
    rows = [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
    if task_type in (AnalysisTaskType.REDUNDANCY, AnalysisTaskType.DUPLICATE_OBJECTS):
        return len({r.get("set_number") for r in rows})
    if task_type == AnalysisTaskType.IMPACT:
        return sum(1 for r in rows if r.get("impact_type") == "최대 안전 이동 위치")
    return len(rows)


async def run_redundancy_analysis_task(device_id: int, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """중복 정책 분석 백그라운드 진입점.

    요청 스코프 세션은 응답 후 닫히므로 여기서 자체 세션을 연다.
    """
    async with SessionLocal() as db:
        # 빠른 분석은 포함 관계까지 찾는다 (삭제 워크플로우는 사내 기준대로 완전 일치만 — 기본값)
        await _run_redundancy_analysis(db, device_id, requested_by_user_id, requested_by_username, logical=True)


async def _run_redundancy_analysis(db: AsyncSession, device_id: int, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None, logical: bool = False):
    """
    중복 정책 분석 작업을 실행합니다.

    1. 분석 작업을 생성(Pending)하고 락을 획득합니다.
    2. 상태를 'in_progress'로 변경합니다.
    3. RedundancyAnalyzer를 호출하여 중복 세트를 식별합니다.
    4. 분석 결과를 JSON으로 직렬화하여 analysis_results 테이블에 저장합니다.
    5. 작업 상태를 'success' 또는 'failure'로 업데이트합니다.
    """
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return

    async with device_lock:
        logger.info(f"중복 정책 분석 시작. Device ID: {device_id}")

        # [단계 1] 분석 작업 레코드 생성
        task_create = AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.REDUNDANCY,
            created_at=get_kst_now(),
            params={},
            requested_by_user_id=requested_by_user_id,
            requested_by_username=requested_by_username,
        )
        task = await crud.analysis.create_analysis_task(db, obj_in=task_create)

        # [단계 2] 상태를 'in_progress'로 업데이트
        task_update = AnalysisTaskUpdate(
            started_at=get_kst_now(),
            task_status='in_progress'
        )
        task = await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
        await log_activity(db, title="중복 정책 분석 시작", message=f"중복 정책 분석 시작", type="info", category="analysis", device_id=device_id)

        try:
            # [단계 3] 실제 분석 로직 실행
            # logical=True: 상위 정책이 하위 정책을 포함하는 경우까지(빠른 분석)
            # logical=False: 해소된 값이 완전히 같은 경우만(삭제 워크플로우 — 사내 절차의 '중복' 정의)
            analyzer = RedundancyAnalyzer(db_session=db, task=task)
            analysis_sets = await (analyzer.analyze_logical() if logical else analyzer.analyze())

            # [단계 4] 결과 저장
            if analysis_sets:
                # 중간 단계 테이블(redundancypolicysets)에 상세 데이터 저장
                await crud.analysis.create_redundancy_policy_sets(db, sets_in=analysis_sets)
                
                # 최종 결과물 통합 조회를 위해 다시 로드 후 JSON 직렬화
                final_results_with_policy = await crud.analysis.get_redundancy_policy_sets_by_task(db, task_id=task.id)
                result_data_json = jsonable_encoder(final_results_with_policy)

                # analysis_results 테이블에 영구 저장 (기존 결과 있을 경우 업데이트)
                result_to_store = AnalysisResultCreate(
                    device_id=device_id,
                    analysis_type=AnalysisTaskType.REDUNDANCY.value,
                    result_data=result_data_json,
                    task_id=task.id
                )
                await crud.analysis.create_or_update_analysis_result(db, obj_in=result_to_store)

            # [단계 5] 성공 상태로 종료
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='success',
                result_count=await _stored_result_count(db, task.id, AnalysisTaskType.REDUNDANCY),
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="중복 정책 분석 완료", message=f"중복 정책 분석 완료", type="success", category="analysis", device_id=device_id)
            logger.info(f"중복 정책 분석 성공. Task ID: {task.id}")

        except Exception as e:
            logger.error(f"중복 정책 분석 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='failure',
                error_message=str(e)
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="중복 정책 분석 실패", message=f"중복 정책 분석 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)


async def run_unused_analysis_task(device_id: int, days: int = 90, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """미사용 정책 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_unused_analysis(db, device_id, days, requested_by_user_id, requested_by_username)


async def _run_unused_analysis(db: AsyncSession, device_id: int, days: int = 90, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """
    미사용 정책 분석 작업을 실행합니다.
    장기간(기본 90일) 동안 트래픽 매칭이 발생하지 않은 정책을 찾아냅니다.
    """
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return

    async with device_lock:
        logger.info(f"미사용 정책 분석 시작. Device ID: {device_id}, 기준일: {days}일")

        task_create = AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.UNUSED,
            created_at=get_kst_now(),
            params={"days": days},
            requested_by_user_id=requested_by_user_id,
            requested_by_username=requested_by_username,
        )
        task = await crud.analysis.create_analysis_task(db, obj_in=task_create)

        task_update = AnalysisTaskUpdate(
            started_at=get_kst_now(),
            task_status='in_progress'
        )
        task = await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
        await log_activity(db, title="미사용 정책 분석 시작", message=f"미사용 정책 분석 시작 (기준: {days}일)", type="info", category="analysis", device_id=device_id)

        try:
            # 분석 엔진 실행
            analyzer = UnusedPolicyAnalyzer(db_session=db, task=task, days=days)
            results = await analyzer.analyze()

            if results:
                # 결과를 JSON으로 변환하여 저장
                result_data_json = jsonable_encoder(results)

                result_to_store = AnalysisResultCreate(
                    device_id=device_id,
                    analysis_type=AnalysisTaskType.UNUSED.value,
                    result_data=result_data_json,
                    task_id=task.id
                )
                await crud.analysis.create_or_update_analysis_result(db, obj_in=result_to_store)

            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='success',
                result_count=await _stored_result_count(db, task.id, AnalysisTaskType.UNUSED),
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="미사용 정책 분석 완료", message=f"미사용 정책 분석 완료", type="success", category="analysis", device_id=device_id)
            logger.info(f"미사용 정책 분석 성공. Task ID: {task.id}")

        except Exception as e:
            logger.error(f"미사용 정책 분석 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='failure',
                error_message=str(e)
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="미사용 정책 분석 실패", message=f"미사용 정책 분석 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)


async def run_impact_analysis_task(device_id: int, target_policy_ids: List[int], reference_policy_id: Optional[int] = None, move_direction: Optional[str] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """정책 이동 영향도 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_impact_analysis(db, device_id, target_policy_ids, reference_policy_id, move_direction, requested_by_user_id, requested_by_username)


async def _run_impact_analysis(db: AsyncSession, device_id: int, target_policy_ids: List[int], reference_policy_id: Optional[int] = None, move_direction: Optional[str] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """
    정책 위치 이동 시 영향도 분석 작업을 실행합니다.
    이동 경로상에 있는 정책들과의 충돌 또는 가림(Shadowing) 현상을 미리 확인합니다.
    """
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return

    async with device_lock:
        if isinstance(target_policy_ids, int):
            target_policy_ids = [target_policy_ids]

        task_create = AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.IMPACT,
            created_at=get_kst_now(),
            params={"target_policy_ids": target_policy_ids, "reference_policy_id": reference_policy_id, "move_direction": move_direction},
            requested_by_user_id=requested_by_user_id,
            requested_by_username=requested_by_username,
        )
        task = await crud.analysis.create_analysis_task(db, obj_in=task_create)

        task_update = AnalysisTaskUpdate(
            started_at=get_kst_now(),
            task_status='in_progress'
        )
        task = await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
        await log_activity(db, title="영향도 분석 시작", message=f"정책 이동 영향도 분석 시작", type="info", category="analysis", device_id=device_id)

        try:
            # 영향 분석 엔진 실행
            analyzer = ImpactAnalyzer(
                db_session=db,
                task=task,
                target_policy_ids=target_policy_ids,
                reference_policy_id=reference_policy_id,
                move_direction=move_direction
            )
            result = await analyzer.analyze()

            if result:
                result_data_json = jsonable_encoder(result)

                result_to_store = AnalysisResultCreate(
                    device_id=device_id,
                    analysis_type=AnalysisTaskType.IMPACT.value,
                    result_data=result_data_json,
                    task_id=task.id
                )
                await crud.analysis.create_or_update_analysis_result(db, obj_in=result_to_store)

            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='success',
                result_count=await _stored_result_count(db, task.id, AnalysisTaskType.IMPACT),
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="영향도 분석 완료", message=f"정책 이동 영향도 분석 완료", type="success", category="analysis", device_id=device_id)
            logger.info(f"정책이동 영향 분석 성공. Task ID: {task.id}")

        except Exception as e:
            logger.error(f"정책이동 영향 분석 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='failure',
                error_message=str(e)
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="영향도 분석 실패", message=f"정책 이동 영향도 분석 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)


async def run_unreferenced_objects_analysis_task(device_id: int, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """미참조 객체 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_unreferenced_objects_analysis(db, device_id, requested_by_user_id, requested_by_username)


async def _run_unreferenced_objects_analysis(db: AsyncSession, device_id: int, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """
    미참조 객체 분석 작업을 실행합니다.
    어떤 정책에서도 사용되지 않는 고립된 네트워크/서비스 객체를 탐지합니다.
    """
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return

    async with device_lock:
        logger.info(f"미참조 객체 분석 시작. Device ID: {device_id}")

        task_create = AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.UNREFERENCED_OBJECTS,
            created_at=get_kst_now(),
            params={},
            requested_by_user_id=requested_by_user_id,
            requested_by_username=requested_by_username,
        )
        task = await crud.analysis.create_analysis_task(db, obj_in=task_create)

        task_update = AnalysisTaskUpdate(
            started_at=get_kst_now(),
            task_status='in_progress'
        )
        task = await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
        await log_activity(db, title="미참조 객체 분석 시작", message=f"미참조 객체 분석 시작", type="info", category="analysis", device_id=device_id)

        try:
            # 미참조 객체 분석 엔진 실행
            analyzer = UnreferencedObjectsAnalyzer(db_session=db, task=task)
            results = await analyzer.analyze()

            if results:
                result_data_json = jsonable_encoder(results)

                result_to_store = AnalysisResultCreate(
                    device_id=device_id,
                    analysis_type=AnalysisTaskType.UNREFERENCED_OBJECTS.value,
                    result_data=result_data_json,
                    task_id=task.id
                )
                await crud.analysis.create_or_update_analysis_result(db, obj_in=result_to_store)

            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='success',
                result_count=await _stored_result_count(db, task.id, AnalysisTaskType.UNREFERENCED_OBJECTS),
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="미참조 객체 분석 완료", message=f"미참조 객체 분석 완료", type="success", category="analysis", device_id=device_id)
            logger.info(f"미참조 객체 분석 성공. Task ID: {task.id}")

        except Exception as e:
            logger.error(f"미참조 객체 분석 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='failure',
                error_message=str(e)
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="미참조 객체 분석 실패", message=f"미참조 객체 분석 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)



async def run_risky_ports_analysis_task(device_id: int, target_policy_ids: Optional[List[int]] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """위험 포트 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_risky_ports_analysis(db, device_id, target_policy_ids, requested_by_user_id, requested_by_username)


async def _run_risky_ports_analysis(db: AsyncSession, device_id: int, target_policy_ids: Optional[List[int]] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """
    위험 포트 정책 분석을 실행하고 결과를 저장합니다.
    target_policy_ids가 제공되면 해당 정책들만 분석하고, 없으면 모든 정책을 분석합니다.
    """
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return

    async with device_lock:
        logger.info(f"위험 포트 정책 분석 작업 시작. Device ID: {device_id}, Target Policy IDs: {target_policy_ids}")

        task_create = AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.RISKY_PORTS,
            created_at=get_kst_now(),
            params={"target_policy_ids": target_policy_ids},
            requested_by_user_id=requested_by_user_id,
            requested_by_username=requested_by_username,
        )
        task = await crud.analysis.create_analysis_task(db, obj_in=task_create)

        task_update = AnalysisTaskUpdate(
            started_at=get_kst_now(),
            task_status='in_progress'
        )
        task = await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
        await log_activity(db, title="위험 포트 분석 시작", message=f"위험 포트 분석 시작", type="info", category="analysis", device_id=device_id)

        try:
            analyzer = RiskyPortsAnalyzer(db_session=db, task=task, target_policy_ids=target_policy_ids)
            results = await analyzer.analyze()

            if results:
                result_data_json = jsonable_encoder(results)

                result_to_store = AnalysisResultCreate(
                    device_id=device_id,
                    analysis_type=AnalysisTaskType.RISKY_PORTS.value,
                    result_data=result_data_json,
                    task_id=task.id
                )
                await crud.analysis.create_or_update_analysis_result(db, obj_in=result_to_store)
                logger.info(f"Device ID {device_id}에 대한 위험 포트 정책 분석 결과를 저장했습니다.")

            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='success',
                result_count=await _stored_result_count(db, task.id, AnalysisTaskType.RISKY_PORTS),
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="위험 포트 분석 완료", message=f"위험 포트 분석 완료", type="success", category="analysis", device_id=device_id)
            logger.info(f"위험 포트 정책 분석 작업 성공. Task ID: {task.id}")

        except Exception as e:
            logger.error(f"위험 포트 정책 분석 작업 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='failure',
                error_message=str(e)
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="위험 포트 분석 실패", message=f"위험 포트 분석 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)


async def run_over_permissive_analysis_task(device_id: int, target_policy_ids: Optional[List[int]] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """과허용정책 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_over_permissive_analysis(db, device_id, target_policy_ids, requested_by_user_id, requested_by_username)


async def _run_over_permissive_analysis(db: AsyncSession, device_id: int, target_policy_ids: Optional[List[int]] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """
    과허용정책 분석을 실행하고 결과를 저장합니다.
    target_policy_ids가 제공되면 해당 정책들만 분석하고, 없으면 모든 정책을 분석합니다.
    """
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return

    async with device_lock:
        logger.info(f"과허용정책 분석 작업 시작. Device ID: {device_id}, Target Policy IDs: {target_policy_ids}")

        task_create = AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.OVER_PERMISSIVE,
            created_at=get_kst_now(),
            params={"target_policy_ids": target_policy_ids},
            requested_by_user_id=requested_by_user_id,
            requested_by_username=requested_by_username,
        )
        task = await crud.analysis.create_analysis_task(db, obj_in=task_create)

        task_update = AnalysisTaskUpdate(
            started_at=get_kst_now(),
            task_status='in_progress'
        )
        task = await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
        await log_activity(db, title="과허용 정책 분석 시작", message=f"과허용 정책 분석 시작", type="info", category="analysis", device_id=device_id)

        try:
            analyzer = OverPermissiveAnalyzer(db_session=db, task=task, target_policy_ids=target_policy_ids)
            results = await analyzer.analyze()

            if results:
                result_data_json = jsonable_encoder(results)

                result_to_store = AnalysisResultCreate(
                    device_id=device_id,
                    analysis_type=AnalysisTaskType.OVER_PERMISSIVE.value,
                    result_data=result_data_json,
                    task_id=task.id
                )
                await crud.analysis.create_or_update_analysis_result(db, obj_in=result_to_store)
                logger.info(f"Device ID {device_id}에 대한 과허용정책 분석 결과를 저장했습니다.")

            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='success',
                result_count=await _stored_result_count(db, task.id, AnalysisTaskType.OVER_PERMISSIVE),
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="과허용 정책 분석 완료", message=f"과허용 정책 분석 완료", type="success", category="analysis", device_id=device_id)
            logger.info(f"과허용정책 분석 작업 성공. Task ID: {task.id}")

        except Exception as e:
            logger.error(f"과허용정책 분석 작업 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='failure',
                error_message=str(e)
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="과허용 정책 분석 실패", message=f"과허용 정책 분석 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)


async def run_unused_ng_policy_analysis_task(device_id: int, reference_date: Optional[date] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """미사용 NG 정책 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_unused_ng_policy_analysis(db, device_id, reference_date, requested_by_user_id, requested_by_username)


async def _run_unused_ng_policy_analysis(db: AsyncSession, device_id: int, reference_date: Optional[date] = None, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """
    미사용 NG 정책 분석 작업을 실행합니다.
    활성 정책 전량에 신청정보·사용이력(라이브 수집)·시작일/경과일·AD/NG 정책 여부를
    부가한 리포트를 만듭니다(행 필터링 없음 — 판단은 사용자가 Excel에서 직접 함).
    """
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return

    async with device_lock:
        logger.info(f"미사용 NG 정책 분석 시작. Device ID: {device_id}, 기준일: {reference_date}")

        task_create = AnalysisTaskCreate(
            device_id=device_id,
            task_type=AnalysisTaskType.UNUSED_NG_POLICY,
            created_at=get_kst_now(),
            params={"reference_date": reference_date.isoformat() if reference_date else None},
            requested_by_user_id=requested_by_user_id,
            requested_by_username=requested_by_username,
        )
        task = await crud.analysis.create_analysis_task(db, obj_in=task_create)

        task_update = AnalysisTaskUpdate(
            started_at=get_kst_now(),
            task_status='in_progress'
        )
        task = await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
        await log_activity(db, title="미사용 NG 정책 분석 시작", message=f"미사용 NG 정책 분석 시작", type="info", category="analysis", device_id=device_id)

        try:
            analyzer = UnusedNgPolicyAnalyzer(db_session=db, task=task, reference_date=reference_date)
            results = await analyzer.analyze()

            if results:
                result_data_json = jsonable_encoder(results)

                result_to_store = AnalysisResultCreate(
                    device_id=device_id,
                    analysis_type=AnalysisTaskType.UNUSED_NG_POLICY.value,
                    result_data=result_data_json,
                    task_id=task.id
                )
                await crud.analysis.create_or_update_analysis_result(db, obj_in=result_to_store)

            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='success',
                result_count=await _stored_result_count(db, task.id, AnalysisTaskType.UNUSED_NG_POLICY),
                error_message=analyzer.usage_warning,
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="미사용 NG 정책 분석 완료", message=f"미사용 NG 정책 분석 완료", type="success", category="analysis", device_id=device_id)
            logger.info(f"미사용 NG 정책 분석 성공. Task ID: {task.id}")

        except Exception as e:
            logger.error(f"미사용 NG 정책 분석 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            task_update = AnalysisTaskUpdate(
                completed_at=get_kst_now(),
                task_status='failure',
                error_message=str(e)
            )
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=task_update)
            await log_activity(db, title="미사용 NG 정책 분석 실패", message=f"미사용 NG 정책 분석 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)


async def _run_db_analysis(
    db: AsyncSession, device_id: int, task_type: AnalysisTaskType, label: str, params: Optional[dict],
    make_analyzer, requested_by_user_id: Optional[int], requested_by_username: Optional[str],
):
    """DB만 읽는 단발성 분석의 공통 실행 흐름(태스크 생성 → 실행 → 결과 저장 → 상태·알림)."""
    device_lock = _get_device_analysis_lock(device_id)
    if device_lock.locked():
        logger.warning(f"분석 작업이 이미 진행 중입니다. Device ID: {device_id}")
        return
    async with device_lock:
        task = await crud.analysis.create_analysis_task(db, obj_in=AnalysisTaskCreate(
            device_id=device_id, task_type=task_type, created_at=get_kst_now(), params=params,
            requested_by_user_id=requested_by_user_id, requested_by_username=requested_by_username,
        ))
        task = await crud.analysis.update_analysis_task(
            db, db_obj=task, obj_in=AnalysisTaskUpdate(started_at=get_kst_now(), task_status='in_progress'))
        await log_activity(db, title=f"{label} 시작", message=f"{label} 시작", type="info", category="analysis", device_id=device_id)
        try:
            results = await make_analyzer(task).analyze()
            if results:
                await crud.analysis.create_or_update_analysis_result(db, obj_in=AnalysisResultCreate(
                    device_id=device_id, analysis_type=task_type.value,
                    result_data=jsonable_encoder(results), task_id=task.id,
                ))
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=AnalysisTaskUpdate(
                completed_at=get_kst_now(), task_status='success',
                result_count=await _stored_result_count(db, task.id, task_type),
            ))
            await log_activity(db, title=f"{label} 완료", message=f"{label} 완료", type="success", category="analysis", device_id=device_id)
        except Exception as e:
            logger.error(f"{label} 실패. Task ID: {task.id}, Error: {e}", exc_info=True)
            await crud.analysis.update_analysis_task(db, db_obj=task, obj_in=AnalysisTaskUpdate(
                completed_at=get_kst_now(), task_status='failure', error_message=str(e)))
            await log_activity(db, title=f"{label} 실패", message=f"{label} 실패: {str(e)[:200]}", type="error", category="analysis", device_id=device_id)


async def run_policy_expiry_analysis_task(device_id: int, days: int = 30, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """임시 정책 만료 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_db_analysis(
            db, device_id, AnalysisTaskType.POLICY_EXPIRY, "만료 정책 분석", {"days": days},
            lambda task: PolicyExpiryAnalyzer(db, task, days=days),
            requested_by_user_id, requested_by_username,
        )


async def run_duplicate_objects_analysis_task(device_id: int, requested_by_user_id: Optional[int] = None, requested_by_username: Optional[str] = None):
    """중복 객체 분석 백그라운드 진입점. 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run_db_analysis(
            db, device_id, AnalysisTaskType.DUPLICATE_OBJECTS, "중복 객체 분석", None,
            lambda task: DuplicateObjectsAnalyzer(db, task),
            requested_by_user_id, requested_by_username,
        )
