"""와이드 정책 분석 백그라운드 실행.

deletion_workflow/tasks.py 패턴을 따른다: 엔드포인트가 만든 PENDING AnalysisTask를
이어받아 자체 세션에서 실행하고, 프로젝트별 asyncio.Lock으로 동시 실행을 막는다.

프로젝트 파일 슬롯(task_id/slot):
- 0/config: {"policy_id", "mapping", "log_period", "limits", "existing_policy_ids"(증분 분석, 선택)} (예전 "group_options"는 읽지 않음)
- 1/input_csv: 원본 로그 CSV
- 2/dedup_cache: gzip JSON {"csv_sha1", "mapping", "use_zones", "result"}
- 3/result_json, 3/result_xlsx: 결과
"""

import asyncio
import gzip
import hashlib
import json
import logging
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.core.executors import CPU_EXECUTOR
from app.core.time_utils import get_kst_now
from app.crud import crud_analysis_project as pcrud
from app.db.session import SessionLocal
from app.models.policy import Policy
from app.schemas.analysis import AnalysisTaskUpdate
from app.services.wide_policy.csv_reader import dedup_flows
from app.services.wide_policy.grouping import load_groups
from app.services.wide_policy.ngf_objects import load_object_index
from app.services.wide_policy.pipeline import run_pipeline
from app.services.wide_policy.scope import load_policy_scope
from app.services.wide_policy.types import ColumnMapping, DedupResult, Limits

logger = logging.getLogger(__name__)

MSG_NO_CSV = "로그 CSV를 먼저 올려 주세요."
MSG_NO_POLICY = "대상 정책을 먼저 선택해 주세요."
MSG_EXISTING_GONE = "선택한 기존 분석정책이 장비에서 사라졌습니다. 기존 분석정책을 다시 선택해 주세요."

_project_locks: dict[int, asyncio.Lock] = {}


def _get_project_lock(project_id: int) -> asyncio.Lock:
    return _project_locks.setdefault(project_id, asyncio.Lock())


async def run_wide_policy_task(analysis_task_id: int, project_id: int) -> None:
    """백그라운드 진입점. 요청 스코프 세션 대신 자체 세션을 연다."""
    async with SessionLocal() as db:
        await _run(db, analysis_task_id, project_id)


async def _run(db: AsyncSession, analysis_task_id: int, project_id: int) -> None:
    task = await crud.analysis.get_analysis_task(db, analysis_task_id)
    if not task:
        logger.error(f"AnalysisTask {analysis_task_id}를 찾을 수 없습니다.")
        return

    lock = _get_project_lock(project_id)
    if lock.locked():
        await crud.analysis.update_analysis_task(
            db, db_obj=task,
            obj_in=AnalysisTaskUpdate(
                task_status='failure', completed_at=get_kst_now(),
                error_message="이미 다른 태스크가 실행 중입니다. 잠시 후 다시 시도하세요.",
            ),
        )
        return

    async with lock:
        task = await crud.analysis.update_analysis_task(
            db, db_obj=task,
            obj_in=AnalysisTaskUpdate(started_at=get_kst_now(), task_status='in_progress'),
        )
        try:
            policy_count = await _execute(db, analysis_task_id, project_id)
            await crud.analysis.update_analysis_task(
                db, db_obj=task,
                obj_in=AnalysisTaskUpdate(
                    completed_at=get_kst_now(), task_status='success', result_count=policy_count,
                ),
            )
            logger.info(f"와이드 정책 분석 성공. Project {project_id}, AnalysisTask {analysis_task_id} (100%)")
        except Exception as e:
            logger.exception(f"와이드 정책 분석 실패. Project {project_id}, AnalysisTask {analysis_task_id}: {e}")
            await db.rollback()
            project = await pcrud.get_project(db, project_id)
            if project is not None:
                await pcrud.update_project_status(db, project, "draft")
            await crud.analysis.update_analysis_task(
                db, db_obj=task,
                obj_in=AnalysisTaskUpdate(
                    completed_at=get_kst_now(), task_status='failure', error_message=str(e),
                ),
            )


def _progress(project_id: int, percent: int, step: str) -> None:
    # AnalysisTask에 진행률 컬럼이 없어(스키마 변경 금지) 단계 진행은 로그로만 남긴다.
    logger.info(f"와이드 정책 분석 Project {project_id}: {percent}% {step}")


def _sha1(raw: bytes) -> str:
    return hashlib.sha1(raw).hexdigest()


def _encode_cache(key: dict, dedup: DedupResult) -> bytes:
    """중복 제거 캐시를 gzip JSON으로 만든다 (CPU 작업 — 실행기에서 호출)."""
    return gzip.compress(json.dumps({**key, "result": dedup.to_dict()}).encode(), compresslevel=6)


def _load_cache(blob: bytes, key: dict) -> Optional[DedupResult]:
    """키가 같으면 캐시된 DedupResult, 다르거나 깨졌으면 None (CPU 작업 — 실행기에서 호출)."""
    try:
        cached = json.loads(gzip.decompress(blob))
        if any(cached.get(k) != v for k, v in key.items()):
            return None
        return DedupResult.from_dict(cached["result"])
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.warning(f"중복 제거 캐시를 읽지 못했습니다: {e}")
        return None


async def _execute(db: AsyncSession, analysis_task_id: int, project_id: int) -> int:
    """결과를 저장하고 분석정책 수를 돌려준다. 실패 시 예외."""
    project = await pcrud.get_project(db, project_id)
    if not project:
        raise ValueError("프로젝트를 찾을 수 없습니다.")
    device = await crud.device.get_device(db=db, device_id=project.device_id)
    if not device:
        raise ValueError("장비를 찾을 수 없습니다.")
    vendor = (device.vendor or "").lower()

    csv_file = await pcrud.get_file(db, project_id, 1, "input_csv")
    if csv_file is None or not csv_file.file_data:
        raise ValueError(MSG_NO_CSV)
    config_file = await pcrud.get_file(db, project_id, 0, "config")
    config = json.loads(config_file.file_data) if config_file is not None else {}
    if not config.get("policy_id") or not config.get("mapping"):
        raise ValueError(MSG_NO_POLICY)

    mapping = ColumnMapping.from_dict(config["mapping"])
    use_zones = vendor != "ngf" and bool(mapping.src_zone) and bool(mapping.dst_zone)
    raw = csv_file.file_data
    db.expunge(csv_file)  # 세션이 CSV bytes를 붙잡고 있지 않도록
    del csv_file
    loop = asyncio.get_running_loop()

    _progress(project_id, 10, "로그 중복 제거")
    csv_sha1 = await loop.run_in_executor(CPU_EXECUTOR, _sha1, raw)
    cache_key = {"csv_sha1": csv_sha1, "mapping": mapping.to_dict(), "use_zones": use_zones}
    dedup = None
    cache_file = await pcrud.get_file(db, project_id, 2, "dedup_cache")
    if cache_file is not None:
        dedup = await loop.run_in_executor(CPU_EXECUTOR, _load_cache, cache_file.file_data, cache_key)
        if dedup is None:
            logger.info(f"Project {project_id}: 중복 제거 캐시가 맞지 않아 다시 계산합니다.")
    if dedup is None:
        dedup = await loop.run_in_executor(CPU_EXECUTOR, dedup_flows, raw, mapping, use_zones)
        payload = await loop.run_in_executor(CPU_EXECUTOR, _encode_cache, cache_key, dedup)
        await pcrud.upsert_file(db, project_id=project_id, task_id=2, slot="dedup_cache",
                                filename="dedup_cache.json.gz", data=payload,
                                analysis_task_id=analysis_task_id)
        await db.commit()
        del payload
    del raw  # run_pipeline 동안 CSV bytes를 들고 있지 않는다

    _progress(project_id, 40, "원 정책 범위 확인")
    scope = await load_policy_scope(db, int(config["policy_id"]), vendor)
    existing = []
    for pid in config.get("existing_policy_ids") or []:
        policy = await db.get(Policy, int(pid))
        if policy is None or policy.device_id != project.device_id or not policy.is_active:
            raise ValueError(MSG_EXISTING_GONE)
        existing.append(await load_policy_scope(db, int(pid), vendor))
    groups = await load_groups(db)
    limits = Limits.from_dict(config.get("limits") or {})
    # 붙여넣기 양식에서 같은 값의 기존 서비스 객체를 재활용(NGF는 배치파일 생성 때 따로 재활용)
    service_names = None if vendor == "ngf" else (await load_object_index(db, project.device_id)).services

    _progress(project_id, 60, "분석정책 생성·검증")
    result, xlsx = await loop.run_in_executor(
        CPU_EXECUTOR, run_pipeline, dedup, scope, groups, limits, config.get("log_period") or "", vendor,
        service_names, existing or None,
    )

    _progress(project_id, 90, "결과 저장")
    await pcrud.upsert_file(db, project_id=project_id, task_id=3, slot="result_json",
                            filename="wide_policy_result.json",
                            data=json.dumps(result, ensure_ascii=False).encode(),
                            analysis_task_id=analysis_task_id)
    await pcrud.upsert_file(db, project_id=project_id, task_id=3, slot="result_xlsx",
                            filename="wide_policy_result.xlsx", data=xlsx,
                            analysis_task_id=analysis_task_id)
    await pcrud.update_project_status(db, project, "completed")
    await db.commit()
    return result["summary"]["policy_count"]
