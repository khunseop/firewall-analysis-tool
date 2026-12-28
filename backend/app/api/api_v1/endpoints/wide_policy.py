"""광대역 정책 대체(wide_policy_replacement) 프로젝트 API.

프로젝트 CRUD는 공용 analysis_projects 엔드포인트를 쓰고, 여기서는 대상 정책·로그 CSV·옵션 저장,
실행, 결과 조회와 서비스 묶음 설정을 다룬다. 파일 슬롯 규약은 services/wide_policy/tasks.py 참고.
"""

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud, schemas
from app.api.api_v1.endpoints.deletion_workflow import _content_disposition
from app.core.auth import get_current_user
from app.core.time_utils import get_kst_now
from app.crud import crud_analysis_project as pcrud
from app.db.session import get_db
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.policy import Policy
from app.models.user import User
from app.schemas.analysis import AnalysisTaskCreate
from app.services.audit_log import log_activity
from app.services.wide_policy.csv_reader import guess_mapping, preview
from app.services.wide_policy.grouping import DEFAULT_SERVICE_GROUPS, SETTING_KEY, load_groups, validate_groups
from app.services.wide_policy.ngf_batch import build_group_xlsx, build_policy_xlsx, ngf_summary
from app.services.wide_policy.ngf_objects import load_object_index
from app.services.wide_policy.scope import load_policy_scope
from app.services.wide_policy.tasks import MSG_NO_CSV, MSG_NO_POLICY, run_wide_policy_task
from app.services.wide_policy.types import ColumnMapping, Limits

router = APIRouter()

MODULE_TYPE = "wide_policy_replacement"
MAX_CSV_BYTES = 300 * 1024 * 1024
_CHUNK = 1024 * 1024
_HEAD_BYTES = 64 * 1024
_POLICY_SEARCH_LIMIT = 50
_MAX_EXISTING = 200
_REQUIRED_COLUMNS = ("src_ip", "dst_ip", "protocol", "dst_port", "application")
_MAPPING_KEYS = tuple(ColumnMapping.__dataclass_fields__)
_RESULT_SLOTS = ((3, "result_json"), (3, "result_xlsx"))
_RUNNING = (AnalysisTaskStatus.PENDING, AnalysisTaskStatus.IN_PROGRESS)
# 수집기가 저장하는 허용 액션 표기: Palo Alto·NGF 모두 "allow" (그 밖은 deny·drop·reset-* 등)
_ALLOW_ACTION = "allow"
MSG_ALLOW_ONLY = "허용(allow) 정책만 대상으로 고를 수 있습니다."
MSG_RUNNING_LOCKED = "분석이 실행 중이라 바꿀 수 없습니다. 끝난 뒤 다시 시도해 주세요."
MSG_RESELECT_TARGET = "대상 정책을 다시 선택해 주세요."


class TargetIn(BaseModel):
    policy_id: int


class ExistingIn(BaseModel):
    policy_ids: List[int] = []


class OptionsIn(BaseModel):
    mapping: Dict[str, Any] = {}
    log_period: Optional[str] = ""
    limits: Dict[str, Any] = {}  # 예전 화면이 보내는 group_options 키는 무시된다


# ── 공통 도우미 ─────────────────────────────

async def _get_project(db: AsyncSession, project_id: int):
    project = await pcrud.get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="프로젝트를 찾을 수 없습니다.")
    if project.module_type != MODULE_TYPE:
        raise HTTPException(status_code=400, detail="광대역 정책 대체 프로젝트가 아닙니다.")
    return project


async def _load_config(db: AsyncSession, project_id: int) -> dict:
    f = await pcrud.get_file(db, project_id, 0, "config")
    return json.loads(f.file_data) if f is not None else {}


async def _save_config(db: AsyncSession, project_id: int, config: dict) -> None:
    await pcrud.upsert_file(db, project_id=project_id, task_id=0, slot="config", filename="config.json",
                            data=json.dumps(config, ensure_ascii=False).encode())


async def _clear_results(db: AsyncSession, project) -> None:
    """결과를 지운다. 결과가 없어졌으니 완료 상태도 해제한다."""
    for task_id, slot in _RESULT_SLOTS:
        await pcrud.delete_file(db, project.id, task_id, slot)
    if project.status == "completed":
        await pcrud.update_project_status(db, project, "draft")


async def _running_task(db: AsyncSession, project_id: int) -> Optional[AnalysisTask]:
    result = await db.execute(
        select(AnalysisTask).where(
            AnalysisTask.analysis_project_id == project_id,
            AnalysisTask.task_type == AnalysisTaskType.WIDE_POLICY_REPLACEMENT,
            AnalysisTask.task_status.in_(_RUNNING),
        ).order_by(AnalysisTask.id.desc())
    )
    return result.scalars().first()


async def _ensure_not_running(db: AsyncSession, project_id: int) -> None:
    """실행 중에는 입력(대상 정책·CSV·옵션)을 바꾸지 못하게 한다."""
    if await _running_task(db, project_id):
        raise HTTPException(status_code=409, detail=MSG_RUNNING_LOCKED)


def _is_allow(policy: Policy) -> bool:
    return (policy.action or "").strip().lower() == _ALLOW_ACTION


def _trim_partial_line(head: bytes) -> bytes:
    """잘린 앞부분에서 마지막 줄바꿈 뒤(끊긴 줄·끊긴 멀티바이트 글자)를 버린다."""
    if head.startswith(b"\xff\xfe"):
        nl = b"\n\x00"
    elif head.startswith(b"\xfe\xff"):
        nl = b"\x00\n"
    else:
        nl = b"\n"
    i = head.rfind(nl)
    while i > 0 and len(nl) == 2 and i % 2:  # utf-16은 짝수 위치의 줄바꿈만 글자 경계
        i = head.rfind(nl, 0, i + 1)
    return head[:i + len(nl)] if i >= 0 else head


def _preview_head(head: bytes, complete: bool) -> tuple[list[str], list[list[str]]]:
    """파일 앞부분만으로 헤더·미리보기 행을 읽는다 (300MB 전체를 디코딩하지 않도록)."""
    return preview(head if complete else _trim_partial_line(head))


async def _csv_header(db: AsyncSession, project_id: int) -> Optional[list[str]]:
    head = await pcrud.get_file_head(db, project_id, 1, "input_csv", _HEAD_BYTES)
    if head is None:
        return None
    _, size, data = head
    header, _ = _preview_head(data, size <= len(data))
    return header


async def _target_policy_alive(db: AsyncSession, project, policy_id) -> bool:
    """저장된 대상 정책이 아직 이 장비의 활성 정책인지 (동기화로 삭제·비활성화될 수 있다)."""
    policy = await db.get(Policy, int(policy_id))
    return policy is not None and policy.device_id == project.device_id and bool(policy.is_active)


async def _target_info(db: AsyncSession, project, policy_id: int) -> dict:
    """대상 정책의 범위 요약 (PUT target 응답·GET 상세의 target)."""
    device = await crud.device.get_device(db=db, device_id=project.device_id)
    scope = await load_policy_scope(db, int(policy_id), (device.vendor if device else "") or "")
    policy = await db.get(Policy, int(policy_id))
    return {
        "rule_name": scope.rule_name,
        # NGF 정책 ID — 예전 분석정책(`<정책 ID>_Analysis…`) 검색에 쓴다
        "rule_id": policy.rule_id if policy else None,
        "unknown_tokens": scope.unknown_tokens,
        "app_default": scope.app_default,
        "applications": sorted(scope.applications) if scope.applications is not None else None,
        "zones_checked": scope.from_zones is not None or scope.to_zones is not None,
    }


def _policy_brief(p: Policy) -> dict:
    return {"id": p.id, "rule_name": p.rule_name, "seq": p.seq, "source": p.source,
            "destination": p.destination, "service": p.service, "application": p.application}


async def _existing_info(db: AsyncSession, project, ids) -> tuple[list[dict], bool]:
    """저장된 기존 분석정책 요약(seq 순)과, 사라진 정책이 있는지."""
    out, missing = [], False
    for pid in ids or []:
        p = await db.get(Policy, int(pid))
        if p is None or p.device_id != project.device_id or not p.is_active:
            missing = True
            continue
        out.append(_policy_brief(p))
    return out, missing


def _groups_response(groups: list[dict], is_default: bool) -> dict:
    return {"groups": groups, "is_default": is_default}


# ── 프로젝트 ─────────────────────────────

@router.get("/projects/{project_id}")
async def get_project_detail(project_id: int, db: AsyncSession = Depends(get_db)):
    """설정·CSV 정보·결과 유무·실행 중 태스크."""
    project = await _get_project(db, project_id)
    device = await crud.device.get_device(db=db, device_id=project.device_id)
    head = await pcrud.get_file_head(db, project_id, 1, "input_csv", _HEAD_BYTES)
    csv_info, header = None, None
    if head is not None:
        filename, size, data = head
        csv_info = {"filename": filename, "size": size}
        header, _ = _preview_head(data, size <= len(data))
    has_result = await pcrud.get_file_head(db, project_id, 3, "result_json", 0) is not None
    running = await _running_task(db, project_id)
    config = await _load_config(db, project_id)
    policy_id = config.get("policy_id")
    policy_missing = bool(policy_id) and not await _target_policy_alive(db, project, policy_id)
    target = await _target_info(db, project, policy_id) if policy_id and not policy_missing else None
    existing, existing_missing = await _existing_info(db, project, config.get("existing_policy_ids"))
    return {
        "config": config,
        "csv": csv_info,
        "header": header,
        "has_result": has_result,
        "running_task_id": running.id if running else None,
        "vendor": device.vendor if device else None,
        "device_name": device.name if device else None,
        "policy_missing": policy_missing,
        "target": target,
        "existing": existing,
        "existing_missing": existing_missing,
        "guess": guess_mapping(header) if header is not None else None,
    }


@router.get("/projects/{project_id}/policies")
async def search_policies(project_id: int, q: str = "", db: AsyncSession = Depends(get_db), alt: str = ""):
    """프로젝트 장비의 활성 허용(allow) 정책을 이름 부분일치로 찾는다 (seq 순, 최대 50).

    alt를 주면 q 또는 alt가 이름에 든 정책을 찾는다 — NGF 정책명 파싱이 바뀌기 전에 만든
    분석정책은 `<정책 ID>_Analysis…`라서 기존 분석정책 기본 검색이 두 이름을 함께 찾는다.
    """
    project = await _get_project(db, project_id)
    stmt = select(Policy).where(
        Policy.device_id == project.device_id,
        Policy.is_active.is_(True),
        func.lower(func.trim(Policy.action)) == _ALLOW_ACTION,
    )
    terms = [t.strip().lower() for t in (q, alt) if t.strip()]
    if terms:
        stmt = stmt.where(or_(*(func.lower(Policy.rule_name).contains(t, autoescape=True) for t in terms)))
    stmt = stmt.order_by(Policy.seq, Policy.id).limit(_POLICY_SEARCH_LIMIT)
    rows = (await db.execute(stmt)).scalars().all()
    return [_policy_brief(p) for p in rows]


@router.put("/projects/{project_id}/target")
async def set_target(project_id: int, body: TargetIn, db: AsyncSession = Depends(get_db)):
    """대상 정책 저장. 정책이 바뀌면 이전 결과를 지운다(객체 한도 옵션은 프로젝트 단위라 유지)."""
    project = await _get_project(db, project_id)
    await _ensure_not_running(db, project_id)
    policy = await db.get(Policy, body.policy_id)
    if policy is None or policy.device_id != project.device_id or not policy.is_active:
        raise HTTPException(status_code=404, detail="이 장비의 정책이 아닙니다.")
    if not _is_allow(policy):
        raise HTTPException(status_code=422, detail=MSG_ALLOW_ONLY)
    target = await _target_info(db, project, policy.id)

    config = await _load_config(db, project_id)
    if config.get("policy_id") != policy.id:
        await _clear_results(db, project)
    config["policy_id"] = policy.id
    await _save_config(db, project_id, config)
    await db.commit()
    return target


@router.put("/projects/{project_id}/existing")
async def set_existing(project_id: int, body: ExistingIn, db: AsyncSession = Depends(get_db)):
    """증분 분석용 기존 분석정책(이전 분석으로 만들어 장비에 반영한 정책들) 저장. 비우면 일반 분석.

    목록이 바뀌면 이전 결과를 지운다. 대상(광대역) 정책 자신은 고를 수 없다.
    """
    project = await _get_project(db, project_id)
    await _ensure_not_running(db, project_id)
    ids = list(dict.fromkeys(body.policy_ids))
    if len(ids) > _MAX_EXISTING:
        raise HTTPException(status_code=422, detail=f"기존 분석정책은 {_MAX_EXISTING}개까지 고를 수 있습니다.")
    config = await _load_config(db, project_id)
    if config.get("policy_id") in ids:
        raise HTTPException(status_code=422, detail="대상 정책은 기존 분석정책으로 고를 수 없습니다.")
    policies = []
    for pid in ids:
        p = await db.get(Policy, pid)
        if p is None or p.device_id != project.device_id or not p.is_active:
            raise HTTPException(status_code=404, detail="이 장비의 정책이 아닙니다.")
        if not _is_allow(p):
            raise HTTPException(status_code=422, detail=MSG_ALLOW_ONLY)
        policies.append(p)
    policies.sort(key=lambda p: (p.seq if p.seq is not None else 1 << 62, p.id))
    ids = [p.id for p in policies]
    if (config.get("existing_policy_ids") or []) != ids:
        await _clear_results(db, project)
    if ids:
        config["existing_policy_ids"] = ids
    else:
        config.pop("existing_policy_ids", None)
    await _save_config(db, project_id, config)
    await db.commit()
    return [_policy_brief(p) for p in policies]


@router.post("/projects/{project_id}/csv")
async def upload_csv(project_id: int, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    """로그 CSV 저장(300MB까지). 중복 제거 캐시와 이전 결과를 지운다."""
    project = await _get_project(db, project_id)
    await _ensure_not_running(db, project_id)
    buf = bytearray()
    while True:
        chunk = await file.read(_CHUNK)
        if not chunk:
            break
        buf += chunk
        if len(buf) > MAX_CSV_BYTES:
            raise HTTPException(status_code=413, detail="300MB 이하 파일만 올릴 수 있습니다.")
    if not buf:
        raise HTTPException(status_code=422, detail="비어 있는 파일입니다.")
    data = bytes(buf)
    del buf
    head = data[:_HEAD_BYTES]
    header, rows = _preview_head(head, len(head) == len(data))
    if not any(h.strip() for h in header):
        raise HTTPException(status_code=422, detail="CSV 첫 줄에서 열 이름을 읽지 못했습니다.")

    filename = file.filename or "log.csv"
    # 이전 CSV를 메모리로 읽지 않도록 upsert 대신 지우고 새로 넣는다
    await pcrud.delete_file(db, project_id, 1, "input_csv")
    await pcrud.delete_file(db, project_id, 2, "dedup_cache")
    await _clear_results(db, project)
    await pcrud.upsert_file(db, project_id=project_id, task_id=1, slot="input_csv",
                            filename=filename, data=data)
    await db.commit()
    return {"filename": filename, "size": len(data), "header": header, "rows": rows,
            "guess": guess_mapping(header)}


def _validate_mapping(raw: Dict[str, Any], header: list[str]) -> dict:
    mapping: dict = {}
    for key in _MAPPING_KEYS:
        value = raw.get(key)
        if value is not None and not isinstance(value, str):
            raise HTTPException(status_code=422, detail=f"열 이름이 올바르지 않습니다: {key}")
        mapping[key] = value.strip() if value and value.strip() else None
    if any(not mapping[k] for k in _REQUIRED_COLUMNS):
        raise HTTPException(status_code=422, detail="필수 열을 모두 지정해 주세요.")
    for value in mapping.values():
        if value and value not in header:
            raise HTTPException(status_code=422, detail=f"CSV에 없는 열입니다: {value}")
    if bool(mapping["src_zone"]) != bool(mapping["dst_zone"]):
        raise HTTPException(status_code=422, detail="출발지존과 목적지존 열은 함께 지정해 주세요.")
    return mapping


# (키, 최소, 최대) — spec §9.1
_LIMIT_BOUNDS = (("max_objects", 2, 100000), ("max_split", 1, 20), ("max_services", 1, 1000))
MSG_BAD_LIMITS = ("객체 한도 옵션이 올바르지 않습니다. 정책당 객체 한도는 2~100000, "
                  "최대 분할 수는 1~20, 정책당 서비스 한도는 1~1000의 정수, 더 넓게는 예/아니오여야 합니다.")


def _validate_limits(raw: Dict[str, Any]) -> dict:
    """빠진 키는 기본값. 숫자는 정수 또는 십진 숫자 문자열만 받는다."""
    error = HTTPException(status_code=422, detail=MSG_BAD_LIMITS)
    result = Limits().to_dict()
    for key, lo, hi in _LIMIT_BOUNDS:
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(value, str):
            value = value.strip()
            if not value.isdecimal():
                raise error
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise error
        result[key] = value
    for key in ("auto_widen", "class_c"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise error
            result[key] = raw[key]
    return result


@router.put("/projects/{project_id}/options")
async def set_options(project_id: int, body: OptionsIn, db: AsyncSession = Depends(get_db)):
    """열 매핑·로그 기간·객체 한도 옵션 저장. 기존 config(policy_id)에 합친다."""
    project = await _get_project(db, project_id)
    await _ensure_not_running(db, project_id)
    header = await _csv_header(db, project_id)
    if header is None:
        raise HTTPException(status_code=409, detail=MSG_NO_CSV)
    mapping = _validate_mapping(body.mapping, header)

    config = await _load_config(db, project_id)
    if not config.get("policy_id"):
        raise HTTPException(status_code=409, detail=MSG_NO_POLICY)
    if not await _target_policy_alive(db, project, config["policy_id"]):
        raise HTTPException(status_code=409, detail=MSG_RESELECT_TARGET)
    config.update(
        mapping=mapping,
        log_period=(body.log_period or "").strip(),
        limits=_validate_limits(body.limits),
    )
    config.pop("group_options", None)  # 예전 묶음별 넓히기 옵션은 더 쓰지 않는다
    await _save_config(db, project_id, config)
    await db.commit()
    return config


@router.post("/projects/{project_id}/run")
async def run_analysis(
    project_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """분석 실행. 진행 상태는 GET /analysis/tasks/{analysis_task_id}로 폴링한다."""
    project = await _get_project(db, project_id)
    if await _running_task(db, project_id):
        raise HTTPException(status_code=409, detail="이미 분석이 실행 중입니다.")
    policy_id = (await _load_config(db, project_id)).get("policy_id")
    if policy_id:  # 대상 정책이 없으면 태스크가 MSG_NO_POLICY로 실패 처리한다
        if not await _target_policy_alive(db, project, policy_id):
            raise HTTPException(status_code=409, detail=MSG_RESELECT_TARGET)
        if not _is_allow(await db.get(Policy, int(policy_id))):
            raise HTTPException(status_code=422, detail=MSG_ALLOW_ONLY)
    await _clear_results(db, project)
    await pcrud.update_project_status(db, project, "running")
    task = await crud.analysis.create_analysis_task(  # 커밋까지 함께 한다
        db,
        obj_in=AnalysisTaskCreate(
            device_id=project.device_id,
            task_type=AnalysisTaskType.WIDE_POLICY_REPLACEMENT,
            analysis_project_id=project_id,
            created_at=get_kst_now(),
            requested_by_user_id=current_user.id,
            requested_by_username=current_user.username,
        ),
    )
    background_tasks.add_task(run_wide_policy_task, task.id, project_id)
    return {"analysis_task_id": task.id}


@router.get("/projects/{project_id}/result")
async def get_result(project_id: int, db: AsyncSession = Depends(get_db)):
    await _get_project(db, project_id)
    f = await pcrud.get_file(db, project_id, 3, "result_json")
    if f is None:
        raise HTTPException(status_code=404, detail="분석 결과가 없습니다.")
    return Response(content=f.file_data, media_type="application/json")


@router.get("/projects/{project_id}/download")
async def download_result(project_id: int, db: AsyncSession = Depends(get_db)):
    project = await _get_project(db, project_id)
    f = await pcrud.get_file(db, project_id, 3, "result_xlsx")
    if f is None:
        raise HTTPException(status_code=404, detail="분석 결과가 없습니다.")
    return Response(
        content=f.file_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": _content_disposition(f"{project.name}_분석정책.xlsx")},
    )


MSG_NGF_ONLY = "NGF 장비 프로젝트에서만 받을 수 있습니다."
MSG_NGF_NO_ZONE = "기준정책 존이 비어 있습니다. 장비를 다시 동기화한 뒤 분석을 다시 실행하세요."
MSG_NGF_NO_GROUP = "그룹객체가 필요한 정책이 없습니다(모든 정책의 출발지·목적지가 60개 이하)."
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _ngf_candidates(db: AsyncSession, project_id: int):
    project = await _get_project(db, project_id)
    device = await crud.device.get_device(db=db, device_id=project.device_id)
    if not device or (device.vendor or "").lower() != "ngf":
        raise HTTPException(status_code=400, detail=MSG_NGF_ONLY)
    f = await pcrud.get_file(db, project_id, 3, "result_json")
    if f is None:
        raise HTTPException(status_code=404, detail="분석 결과가 없습니다.")
    cands = json.loads(f.file_data).get("candidates") or []
    index = await load_object_index(db, project.device_id)
    summary = ngf_summary(cands, index)
    return project, cands, summary, index


async def _ngf_ready(db: AsyncSession, project_id: int):
    project, cands, summary, index = await _ngf_candidates(db, project_id)
    if summary["zone_missing"]:
        raise HTTPException(status_code=409, detail=MSG_NGF_NO_ZONE)
    if summary["errors"]:
        raise HTTPException(status_code=409, detail="; ".join(summary["errors"][:5]))
    return project, cands, summary, index


@router.get("/projects/{project_id}/ngf-check")
async def ngf_check(project_id: int, db: AsyncSession = Depends(get_db)):
    """NGF 배치파일 사전 점검: 새 그룹 수, 존 누락, 서비스 초과, 오류, 기존 객체 이름 충돌 경고(재활용 반영)."""
    _, _, summary, _ = await _ngf_candidates(db, project_id)
    return summary


@router.get("/projects/{project_id}/download/ngf-policies")
async def download_ngf_policies(
    project_id: int, db: AsyncSession = Depends(get_db), inline_groups: bool = False, comment: str = "",
):
    """inline_groups=true: 그룹 배치파일 없이 정책 배치파일 안에 그룹 멤버까지 적은 버전."""
    project, cands, _, index = await _ngf_ready(db, project_id)
    suffix = "_그룹포함" if inline_groups else ""
    return Response(
        content=build_policy_xlsx(cands, inline_groups=inline_groups, comment=comment.strip(), index=index),
        media_type=_XLSX,
        headers={"Content-Disposition": _content_disposition(f"{project.name}_NGF_정책{suffix}.xlsx")},
    )


@router.get("/projects/{project_id}/download/ngf-groups")
async def download_ngf_groups(project_id: int, db: AsyncSession = Depends(get_db)):
    project, cands, summary, index = await _ngf_ready(db, project_id)
    if summary["group_count"] == 0:
        raise HTTPException(status_code=409, detail=MSG_NGF_NO_GROUP)
    return Response(
        content=build_group_xlsx(cands, index=index), media_type=_XLSX,
        headers={"Content-Disposition": _content_disposition(f"{project.name}_NGF_그룹.xlsx")},
    )


# ── 서비스 묶음 설정 ─────────────────────────────

@router.get("/service-groups")
async def get_service_groups(db: AsyncSession = Depends(get_db)):
    groups = await load_groups(db)
    return _groups_response(groups, groups is DEFAULT_SERVICE_GROUPS)


@router.put("/service-groups")
async def put_service_groups(
    groups: List[Any] = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        normalized = validate_groups(groups)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    value = json.dumps(normalized, ensure_ascii=False)
    setting = await crud.settings.get_setting(db, key=SETTING_KEY)
    if setting is None:
        await crud.settings.create_setting(db, schemas.SettingsCreate(
            key=SETTING_KEY, value=value, description="광대역 정책 대체 서비스 묶음"))
    else:
        await crud.settings.update_setting(db=db, db_obj=setting, obj_in=schemas.SettingsUpdate(value=value))
    await log_activity(
        db,
        title="서비스 묶음 설정 변경",
        message=f"광대역 정책 대체 서비스 묶음 {len(normalized)}개 저장 — 수행자: {current_user.username}",
        type="info",
        category="system",
        user_id=current_user.id,
        username=current_user.username,
    )
    return _groups_response(normalized, False)


@router.delete("/service-groups")
async def reset_service_groups(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """기본값으로 되돌린다 (저장된 설정 삭제)."""
    setting = await crud.settings.get_setting(db, key=SETTING_KEY)
    if setting is not None:
        await db.delete(setting)
        await log_activity(
            db,
            title="서비스 묶음 설정 초기화",
            message=f"광대역 정책 대체 서비스 묶음을 기본값으로 되돌림 — 수행자: {current_user.username}",
            type="info",
            category="system",
            user_id=current_user.id,
            username=current_user.username,
        )
    return _groups_response(DEFAULT_SERVICE_GROUPS, True)
