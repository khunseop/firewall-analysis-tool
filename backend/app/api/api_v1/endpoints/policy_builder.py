import json
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud, schemas
from app.api.api_v1.endpoints.deletion_workflow import _content_disposition
from app.core.auth import get_current_user
from app.db.session import get_db
from app.models.device import Device
from app.models.pending_policy_change import PendingPolicyChange
from app.models.policy import Policy
from app.models.user import User
from app.services.policy_builder import object_gap
from app.services.policy_compare import compare_policies
from app.services.policy_builder.cli_generator import (
    generate_address_object_command,
    generate_field_append_command,
    generate_field_delete_command,
    generate_move_command,
    generate_policy_set_command,
    generate_rule_delete_command,
    generate_rule_disable_command,
    generate_service_object_command,
)
from app.services.policy_builder.insertion_analyzer import (
    analyze_insertion,
    build_full_order,
    load_policies_for_builder,
    sort_create_changes,
    sort_modify_changes,
    sort_move_changes,
)
from app.services.policy_builder.ngf_export import (
    MANUAL_TYPES,
    build_worklist_xlsx,
    create_candidates,
    worklist_rows,
)
from app.services.policy_builder.live_verify import LiveVerifyError, verify_pending_changes_against_candidate
from app.services.policy_builder.virtual_policy import resolve_virtual_policies, wrap_existing_policy_as_virtual
from app.services.wide_policy.ngf_batch import build_policy_xlsx, ngf_summary
from app.services.wide_policy.ngf_objects import load_object_index

router = APIRouter()


async def _get_palo_alto_device(db: AsyncSession, device_id: int):
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    if (device.vendor or "").lower() != "paloalto":
        raise HTTPException(status_code=400, detail="이 기능은 Palo Alto 장비에서만 지원됩니다.")
    return device


EDITABLE_VENDORS = ("paloalto", "ngf")


async def _get_editable_device(db: AsyncSession, device_id: int):
    """변경 계획 저장·조회·미리보기는 Palo Alto와 NGF 모두 허용(CLI·장비 비교는 Palo Alto만)."""
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    if (device.vendor or "").lower() not in EDITABLE_VENDORS:
        raise HTTPException(status_code=400, detail="편집모드는 Palo Alto·SECUI NGF 장비에서만 지원됩니다.")
    return device


async def _get_ngf_device(db: AsyncSession, device_id: int):
    device = await crud.device.get_device(db, device_id=device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    if (device.vendor or "").lower() != "ngf":
        raise HTTPException(status_code=400, detail="이 기능은 SECUI NGF 장비에서만 지원됩니다.")
    return device


async def _usernames(db: AsyncSession, user_ids) -> dict:
    ids = [i for i in set(user_ids) if i is not None]
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.username).where(User.id.in_(ids)))
    return dict(rows.all())


UNKNOWN_AUTHOR = "(작성자 미상)"


@router.get("/pending-summary", response_model=List[schemas.PendingSummaryRow])
async def pending_summary(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """변경 계획이 남아 있는 장비마다 내 변경·다른 사람 변경 건수. 장비에 반영하지 않은 채 잊힌 계획을 찾는 용도."""
    rows = await db.execute(
        select(PendingPolicyChange.device_id, Device.name, PendingPolicyChange.created_by_user_id)
        .join(Device, Device.id == PendingPolicyChange.device_id)
        .where(PendingPolicyChange.change_type != "new_object")
    )
    summary: dict = {}
    for device_id, device_name, user_id in rows:
        s = summary.setdefault(device_id, {"device_id": device_id, "device_name": device_name, "mine": 0, "others": 0})
        s["mine" if user_id == current_user.id else "others"] += 1
    return [schemas.PendingSummaryRow(**s) for s in sorted(summary.values(), key=lambda s: (-s["mine"], s["device_name"]))]


@router.get("/{device_id}/pending-changes", response_model=List[schemas.PendingPolicyChange])
async def list_pending_changes(
    device_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Policies 편집모드에서 저장된 대기중 변경사항을 전체 조회합니다(새로고침 후 그리드 복원용)."""
    await _get_editable_device(db, device_id)
    changes = await crud.pending_policy_change.get_by_device(db, device_id)
    names = await _usernames(db, [c.created_by_user_id for c in changes])
    return [
        schemas.PendingPolicyChange.model_validate(c).model_copy(update={
            "created_by_username": names.get(c.created_by_user_id, UNKNOWN_AUTHOR),
            "is_mine": c.created_by_user_id == current_user.id,
        })
        for c in changes
    ]


@router.post("/{device_id}/pending-changes", response_model=schemas.PendingPolicyChange)
async def add_pending_change(
    device_id: int,
    request: schemas.PendingPolicyChangeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """편집모드에서의 생성/수정/삭제/이동 액션 1건을 대기중 변경사항으로 저장합니다."""
    await _get_editable_device(db, device_id)
    return await crud.pending_policy_change.create(db, device_id, request, current_user.id)


@router.post("/{device_id}/pending-changes/bulk", response_model=List[schemas.PendingPolicyChange])
async def add_pending_changes_bulk(
    device_id: int,
    requests: List[schemas.PendingPolicyChangeCreate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """붙여넣은 정책 여러 건을 요청 순서대로 한 번에 저장합니다(건마다 요청하면 수십 건에 수 초가 걸림)."""
    await _get_editable_device(db, device_id)
    return await crud.pending_policy_change.create_many(db, device_id, requests, current_user.id)


@router.patch("/{device_id}/pending-changes/{change_id}", response_model=schemas.PendingPolicyChange)
async def update_pending_change(
    device_id: int,
    change_id: int,
    request: schemas.PendingPolicyChangeUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """기존 대기중 변경사항의 payload를 부분 갱신합니다(예: 신규 생성행의 배치 위치/필드값 변경)."""
    await _get_editable_device(db, device_id)
    change = await crud.pending_policy_change.get_by_id(db, change_id)
    if not change or change.device_id != device_id:
        raise HTTPException(status_code=404, detail="변경사항을 찾을 수 없습니다.")
    return await crud.pending_policy_change.update_payload(db, change, request.payload)


@router.delete("/{device_id}/pending-changes/{change_id}", response_model=schemas.Msg)
async def remove_pending_change(
    device_id: int,
    change_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """대기중 변경사항 1건을 취소(삭제)합니다."""
    await _get_editable_device(db, device_id)
    change = await crud.pending_policy_change.get_by_id(db, change_id)
    if not change or change.device_id != device_id:
        raise HTTPException(status_code=404, detail="변경사항을 찾을 수 없습니다.")
    await crud.pending_policy_change.delete_by_id(db, change)
    return {"msg": "삭제되었습니다."}


@router.delete("/{device_id}/pending-changes/policy/{policy_id}", response_model=schemas.Msg)
async def revert_policy_pending_changes(
    device_id: int,
    policy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """기존 정책 1건에 쌓인 대기중 변경사항(수정/삭제/이동/비활성화)을 모두 취소합니다."""
    await _get_editable_device(db, device_id)
    await crud.pending_policy_change.delete_by_target_policy(db, device_id, policy_id)
    return {"msg": "해당 정책의 변경사항을 취소했습니다."}


@router.post("/{device_id}/compare", response_model=schemas.PolicyCompareResult)
async def compare(
    device_id: int,
    request: schemas.PolicyCompareRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """정책 A와 B(1개 이상, 대기 신규·수정 반영)를 필드별로 비교합니다 — 판정 없이 차이만."""
    if not await crud.device.get_device(db, device_id=device_id):
        raise HTTPException(status_code=404, detail="Device not found")
    try:
        return await compare_policies(
            db, device_id, request.a_id, request.b_ids, defaults=await _load_defaults(db), apply_pending=request.apply_pending,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{device_id}/preview-order", response_model=List[schemas.PreviewPolicyRow])
async def preview_order(
    device_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """편집모드 그리드용 — 대기중 변경사항(생성/수정/삭제/이동)을 모두 적용한 최종 정책 순서를 반환합니다."""
    await _get_editable_device(db, device_id)
    return await build_full_order(db, device_id)


@router.get("/{device_id}/verify", response_model=List[schemas.PolicyVerifyResult])
async def verify_against_device(
    device_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """대기중 변경사항을 모두 적용한 계획된 최종 상태와, 장비의 실제 candidate 설정을 비교한다.
    장비에 아무것도 쓰지 않는다 — 사용자가 이미 장비에서 직접 CLI를 실행했다는 가정 하에,
    그 결과가 계획과 일치하는지만 확인한다."""
    device = await _get_palo_alto_device(db, device_id)
    try:
        return await verify_pending_changes_against_candidate(db, device, await _load_defaults(db))
    except LiveVerifyError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.delete("/{device_id}/pending-changes", response_model=schemas.Msg)
async def clear_pending_changes(
    device_id: int,
    only_mine: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """장비의 대기중 변경사항을 초기화합니다. only_mine이면 요청한 사람이 만든 것만 지웁니다."""
    await _get_editable_device(db, device_id)
    await crud.pending_policy_change.clear_by_device(db, device_id, current_user.id if only_mine else None)
    return {"msg": "초기화되었습니다."}


@router.post("/{device_id}/object-gaps", response_model=schemas.ObjectGapCheckResponse)
async def check_object_gaps(
    device_id: int,
    request: schemas.ObjectGapCheckRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    신규 정책들이 참조하는 주소/서비스 오브젝트 중 장비 DB에 아직 없는 것을 찾습니다.
    """
    await _get_palo_alto_device(db, device_id)
    missing_objects = await object_gap.find_missing_objects(db, device_id, request.new_policies)
    return schemas.ObjectGapCheckResponse(missing_objects=missing_objects)


# frontend PolicyDefaultsSettings.tsx의 DEFAULT_POLICY_BUILDER_DEFAULTS와 동기화되어야 한다.
# 사용자가 Settings에서 한 번도 저장하지 않았더라도 붙여넣기의 빈 컬럼이 채워지지 않는 일이
# 없도록, 설정이 없거나 파싱에 실패하면 이 값으로 폴백한다.
_FALLBACK_POLICY_BUILDER_DEFAULTS = {
    "from_zone": "any", "source": "any", "source_user": "any",
    "to_zone": "any", "destination": "any", "service": "any", "application": "any",
    "log_end": "yes", "log_setting": "",
}


async def _load_defaults(db: AsyncSession) -> dict:
    defaults_setting = await crud.settings.get_setting(db, "policy_builder_defaults")
    if not defaults_setting:
        return dict(_FALLBACK_POLICY_BUILDER_DEFAULTS)
    try:
        return json.loads(defaults_setting.value)
    except (ValueError, TypeError):
        return dict(_FALLBACK_POLICY_BUILDER_DEFAULTS)


async def _reference_rule_name(db: AsyncSession, reference_policy_id: Optional[int]) -> Optional[str]:
    if reference_policy_id is None:
        return None
    reference_policy = await crud.policy.get_policy(db, policy_id=reference_policy_id)
    if not reference_policy:
        raise HTTPException(status_code=400, detail=f"기준 정책 ID {reference_policy_id}를 찾을 수 없습니다.")
    return reference_policy.rule_name


async def _plan_authors(db: AsyncSession, changes, my_id: int) -> List[schemas.PlanAuthor]:
    counts: dict = {}
    for c in changes:
        if c.change_type != "new_object":
            counts[c.created_by_user_id] = counts.get(c.created_by_user_id, 0) + 1
    names = await _usernames(db, counts.keys())
    authors = [schemas.PlanAuthor(username=names.get(uid, UNKNOWN_AUTHOR), count=n, is_me=uid == my_id) for uid, n in counts.items()]
    return sorted(authors, key=lambda a: (not a.is_me, a.username))


@router.post("/{device_id}/plan", response_model=schemas.BulkPolicyPlanResponse)
async def plan_bulk_policy(
    device_id: int,
    request: schemas.BulkPolicyPlanRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """
    Policies 편집모드에서 저장된 모든 대기중 변경사항(생성/수정/삭제/이동)을 모아
    부족한 오브젝트 생성 CLI, 정책 생성/수정/삭제/이동 CLI를 만들고, 삽입·재배치 시
    충돌 여부와 배치 미리보기를 반환합니다.
    """
    device = await _get_palo_alto_device(db, device_id)
    warnings: list = []

    all_changes = await crud.pending_policy_change.get_by_device(db, device_id)
    authors = await _plan_authors(db, all_changes, current_user.id)
    changes = [c for c in all_changes if c.created_by_user_id == current_user.id] if request.only_mine else all_changes
    create_changes = sort_create_changes([c for c in changes if c.change_type == "create"])
    object_changes = [c for c in changes if c.change_type == "new_object"]
    modify_changes = sort_modify_changes([c for c in changes if c.change_type == "modify"])
    delete_changes = [c for c in changes if c.change_type == "delete"]
    move_changes = sort_move_changes([c for c in changes if c.change_type == "move"])

    # --- 신규 생성 (create) --- payload에는 NewPolicyRow 필드 + position/reference_policy_id가
    # 함께 들어있으므로, 후자는 제거하고 NewPolicyRow를 재구성한다.
    new_policies = []
    for i, c in enumerate(create_changes):
        row_fields = {k: v for k, v in c.payload.items() if k not in ("position", "reference_policy_id", "row_index")}
        new_policies.append(schemas.NewPolicyRow(**row_fields, row_index=i))

    new_objects = [schemas.NewObjectSpec(**c.payload) for c in object_changes]

    # 붙여넣은 정책명이 이미 존재하는 활성 정책과 겹치면, PAN-OS의 `set`은 신규 생성이 아니라
    # 기존 정책에 값을 append하는 것과 동일하다 — "새 위치로 삽입"이라는 개념 자체가 성립하지 않으므로
    # 삽입 충돌 검증/이동 명령 생성 대상에서 제외하고 경고로 알린다.
    existing_active_policies = await crud.policy.get_all_active_policies_by_device(db, device_id)
    existing_rule_names = {p.rule_name for p in existing_active_policies}

    # vsys 옵션: 포함 여부는 요청값 > 장비 multi-vsys 값. 신규 생성은 선택 vsys, 기존 정책 변경은 그 정책의 vsys.
    available_vsys = sorted({p.vsys for p in existing_active_policies if p.vsys})
    include_vsys = request.include_vsys if request.include_vsys is not None else (device.multi_vsys or "").lower() == "on"
    selected_vsys = request.vsys or ("vsys1" if "vsys1" in available_vsys or not available_vsys else available_vsys[0])
    vsys = selected_vsys if include_vsys else None

    def _policy_vsys(policy) -> Optional[str]:
        return (policy.vsys or selected_vsys) if include_vsys else None
    duplicate_rule_names = {row.rule_name for row in new_policies if row.rule_name in existing_rule_names}
    for name in sorted(duplicate_rule_names):
        warnings.append(
            f"'{name}'은(는) 이미 존재하는 정책명입니다 — 이 이름으로 신규 생성하면 새 위치로 삽입되는 게 아니라 "
            "기존 정책에 값이 추가(append)됩니다. 위치 이동/삽입 충돌 검증 대상에서는 제외했습니다. "
            "정말 기존 정책을 수정하려는 것이라면 '정책 수정' 기능을, 위치를 옮기려는 것이라면 체크박스로 "
            "기존 정책을 선택해 '선택 이동'을 사용하세요."
        )
    insertable_policies = [row for row in new_policies if row.rule_name not in duplicate_rule_names]

    all_missing_objects = await object_gap.find_missing_objects(db, device_id, new_policies)
    # modify로 추가되는 토큰들도 갭 검사 대상에 포함
    modify_gap_rows = []
    for i, c in enumerate(modify_changes):
        diffs = c.payload or {}
        modify_gap_rows.append(schemas.NewPolicyRow(
            row_index=1000 + i, rule_name=f"modify-{c.id}",
            source=",".join(diffs.get("source", {}).get("added", [])),
            destination=",".join(diffs.get("destination", {}).get("added", [])),
            service=",".join(diffs.get("service", {}).get("added", [])),
        ))
    if modify_gap_rows:
        all_missing_objects += await object_gap.find_missing_objects(db, device_id, modify_gap_rows)

    filled_keys = {f"{obj.object_kind}:{obj.name}" for obj in new_objects}
    seen_missing_keys: set = set()
    missing_objects = []
    for item in all_missing_objects:
        key = f"{item.object_kind}:{item.name}"
        if key in filled_keys or key in seen_missing_keys:
            continue
        seen_missing_keys.add(key)
        missing_objects.append(item)

    object_commands = []
    for obj in new_objects:
        if obj.object_kind == "address":
            command, error = generate_address_object_command(obj, vsys)
        else:
            command, error = generate_service_object_command(obj, vsys)
        object_commands.append(schemas.GeneratedCommand(row_index=0, kind="object", command=command, error=error))

    if missing_objects:
        warnings.append(
            f"아직 값이 입력되지 않은 신규 오브젝트가 {len(missing_objects)}건 있습니다 — "
            "정책 생성 CLI가 존재하지 않는 오브젝트를 참조할 수 있습니다."
        )

    defaults = await _load_defaults(db)

    policy_commands = []
    for row in new_policies:
        command, error, counts = generate_policy_set_command(row, vsys, defaults)
        policy_commands.append(schemas.GeneratedCommand(
            row_index=row.row_index, kind="policy", command=command, error=error, counts=counts or None,
        ))

    conflicts: list = []
    preview_before: list = []
    preview_after: list = []

    # --- 신규 생성 배치의 삽입 위치 (같은 배치의 create 행끼리는 위치를 공유하되, 배치가 다르면
    # (position, reference_policy_id)이 다를 수 있으므로 배치별로 그룹핑해 독립적으로 처리한다.
    # 중복 정책명은 제외) ---
    # 장비 전체 정책(멤버 포함)은 한 번만 읽어 모든 생성 배치·이동 분석에 재사용한다 —
    # 건마다 다시 읽으면 정책 수만 건 장비에서 이동 수십 건에 수 분이 걸리고 서버 전체가 멈춘다.
    real_policies = await load_policies_for_builder(db, device_id) if (create_changes or move_changes) else []

    move_commands = []
    if create_changes and insertable_policies:
        batch_order: list = []
        batches: dict = {}
        for row in insertable_policies:
            batch_payload = create_changes[row.row_index].payload
            key = (batch_payload.get("position", "bottom"), batch_payload.get("reference_policy_id"))
            if key not in batches:
                batches[key] = []
                batch_order.append(key)
            batches[key].append(row)

        for key in batch_order:
            position, reference_policy_id = key
            move_target = schemas.MoveTarget(position=position, reference_policy_id=reference_policy_id)
            batch_rows = batches[key]
            try:
                virtual_policies = await resolve_virtual_policies(db, device_id, batch_rows, new_objects)
                insertion_conflicts, insertion_before, insertion_after, insertion_warnings = await analyze_insertion(
                    db, device_id, virtual_policies, move_target, policies=real_policies,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            conflicts += insertion_conflicts
            preview_before += insertion_before
            preview_after += insertion_after
            warnings.extend(insertion_warnings)

            reference_rule_name = await _reference_rule_name(db, move_target.reference_policy_id)
            for row in batch_rows:
                command, error = generate_move_command(row.rule_name, move_target, reference_rule_name, vsys)
                move_commands.append(schemas.GeneratedCommand(row_index=row.row_index, kind="move", command=command, error=error))

    # --- 기존 정책 이동 (move) ---
    for c in move_changes:
        target_policy = next((p for p in real_policies if p.id == c.target_policy_id), None)
        if not target_policy:
            warnings.append(f"이동 대상 정책(ID {c.target_policy_id})을 찾을 수 없어 건너뜁니다.")
            continue
        move_target = schemas.MoveTarget(
            position=c.payload.get("position", "bottom"),
            reference_policy_id=c.payload.get("reference_policy_id"),
        )
        try:
            virtual = wrap_existing_policy_as_virtual(target_policy)
            move_conflicts, move_before, move_after, move_warnings = await analyze_insertion(
                db, device_id, [virtual], move_target, exclude_policy_ids={target_policy.id},
                policies=real_policies,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not target_policy.enable:
            # 비활성 정책은 트래픽에 영향이 없으므로 이동으로 인한 충돌·가림은 의미가 없다.
            # (같은 계획에서 활성화하더라도 현재 DB 상태 기준으로 판정한다.)
            move_conflicts = []
            move_warnings = move_warnings + [f"'{target_policy.rule_name}'은(는) 현재 비활성 정책이라 이동 충돌 검사를 생략합니다."]
        conflicts += move_conflicts
        preview_before += move_before
        preview_after += move_after
        warnings.extend(move_warnings)

        reference_rule_name = await _reference_rule_name(db, move_target.reference_policy_id)
        command, error = generate_move_command(target_policy.rule_name, move_target, reference_rule_name, _policy_vsys(target_policy))
        move_commands.append(schemas.GeneratedCommand(row_index=c.id, kind="move", command=command, error=error))

    # --- 기존 정책 수정 (modify: set append + delete) ---
    modify_commands = []
    for c in modify_changes:
        target_policy = await crud.policy.get_policy(db, policy_id=c.target_policy_id) if c.target_policy_id else None
        if not target_policy:
            warnings.append(f"수정 대상 정책(ID {c.target_policy_id})을 찾을 수 없어 건너뜁니다.")
            continue
        has_added_values = any((diff or {}).get("added") for diff in (c.payload or {}).values())
        if has_added_values:
            command, error, counts = generate_field_append_command(target_policy.rule_name, c.payload, _policy_vsys(target_policy))
            modify_commands.append(schemas.GeneratedCommand(row_index=c.id, kind="modify", command=command, error=error, counts=counts or None))
        for field, diff in (c.payload or {}).items():
            for value in diff.get("removed", []):
                del_command, del_error = generate_field_delete_command(target_policy.rule_name, field, value, _policy_vsys(target_policy))
                modify_commands.append(schemas.GeneratedCommand(row_index=c.id, kind="modify", command=del_command, error=del_error))

    # --- 기존 정책 삭제 (delete) ---
    delete_commands = []
    for c in delete_changes:
        target_policy = await crud.policy.get_policy(db, policy_id=c.target_policy_id) if c.target_policy_id else None
        if not target_policy:
            warnings.append(f"삭제 대상 정책(ID {c.target_policy_id})을 찾을 수 없어 건너뜁니다.")
            continue
        command, error = generate_rule_delete_command(target_policy.rule_name, _policy_vsys(target_policy))
        delete_commands.append(schemas.GeneratedCommand(row_index=c.id, kind="delete", command=command, error=error))

    # --- 기존 정책 비활성화/활성화 (disable) --- 같은 정책은 마지막 변경만 반영
    disable_commands = []
    last_disable_by_policy = {c.target_policy_id: c for c in changes if c.change_type == "disable" and c.target_policy_id}
    deleted_policy_ids = {c.target_policy_id for c in delete_changes}
    for c in last_disable_by_policy.values():
        if c.target_policy_id in deleted_policy_ids:
            continue  # 삭제 예정 정책에 set을 실행하면 삭제된 룰이 빈 껍데기로 되살아난다
        target_policy = await crud.policy.get_policy(db, policy_id=c.target_policy_id)
        if not target_policy:
            warnings.append(f"비활성화 대상 정책(ID {c.target_policy_id})을 찾을 수 없어 건너뜁니다.")
            continue
        command, error = generate_rule_disable_command(target_policy.rule_name, bool((c.payload or {}).get("disabled", True)), _policy_vsys(target_policy))
        disable_commands.append(schemas.GeneratedCommand(row_index=c.id, kind="disable", command=command, error=error))
    if disable_commands:
        warnings.append(
            "비활성화/활성화 대기중인 정책은 삽입·이동 충돌 분석에 반영되지 않습니다 — "
            "비활성화될 정책도 분석에서는 활성 정책으로 취급되어 충돌로 표시될 수 있습니다."
        )

    return schemas.BulkPolicyPlanResponse(
        missing_objects=missing_objects,
        object_commands=object_commands,
        policy_commands=policy_commands,
        move_commands=move_commands,
        modify_commands=modify_commands,
        delete_commands=delete_commands,
        disable_commands=disable_commands,
        conflicts=conflicts,
        preview_before=preview_before,
        preview_after=preview_after,
        # "신규 정책끼리는 서로 충돌 여부를 검사하지 않습니다" 같은 고정 안내문이 이동/생성 건마다
        # analyze_insertion 호출 횟수만큼 반복 추가되므로, 동일 문구는 한 번만 보이도록 중복 제거한다.
        warnings=list(dict.fromkeys(warnings)),
        include_vsys=include_vsys,
        vsys=selected_vsys,
        available_vsys=available_vsys,
        device_multi_vsys=device.multi_vsys,
        authors=authors,
    )


# ── SECUI NGF: 변경 계획 → 정책 배치파일 + 수동 작업 목록 ─────────────────────────────

_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _ngf_plan(db: AsyncSession, device_id: int, user_id: int, only_mine: bool):
    device = await _get_ngf_device(db, device_id)
    changes = await crud.pending_policy_change.get_by_device(db, device_id)
    if only_mine:
        changes = [c for c in changes if c.created_by_user_id == user_id]
    cands = create_candidates(sort_create_changes([c for c in changes if c.change_type == "create"]))
    index = await load_object_index(db, device_id)
    return device, changes, cands, index


def _download(content: bytes, filename: str) -> Response:
    return Response(content=content, media_type=_XLSX,
                    headers={"Content-Disposition": _content_disposition(filename)})


@router.get("/{device_id}/ngf-batch/check")
async def ngf_batch_check(
    device_id: int,
    only_mine: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """NGF 배치 받기 전 점검: 새 정책 수·수동 작업 수·오류(존·없는 객체)·경고(이름 충돌)."""
    _, changes, cands, index = await _ngf_plan(db, device_id, current_user.id, only_mine)
    summary = ngf_summary(cands, index) if cands else {
        "group_count": 0, "zone_missing": False, "service_over": [], "errors": [], "warnings": []}
    errors = list(summary["errors"])
    if summary["zone_missing"]:
        bad = [c["name"] for c in cands if not c["from_zone"] or not c["to_zone"]]
        errors.insert(0, f"존을 INT/EXT/DMZ/ANY 중 하나로 넣어야 하는 정책: {', '.join(bad[:10]) or '(존 값 확인)'}")
    return {
        "create_count": len(cands),
        "manual_count": sum(1 for c in changes if c.change_type in MANUAL_TYPES)
        + sum(1 for c in changes if c.change_type == "create"),
        "group_count": summary["group_count"],
        "service_over": summary["service_over"],
        "errors": errors,
        "warnings": summary["warnings"],
    }


@router.get("/{device_id}/ngf-batch/policies")
async def ngf_batch_policies(
    device_id: int,
    comment: str = "",
    only_mine: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """새 정책만 담은 NGF 정책 배치파일(그룹 포함 형식, 기존 객체 재활용)."""
    device, _, cands, index = await _ngf_plan(db, device_id, current_user.id, only_mine)
    if not cands:
        raise HTTPException(status_code=409, detail="새 정책이 없습니다.")
    try:
        content = build_policy_xlsx(cands, inline_groups=True, comment=comment.strip(), index=index)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return _download(content, f"{device.name}_NGF_정책.xlsx")


@router.get("/{device_id}/ngf-batch/worklist")
async def ngf_batch_worklist(
    device_id: int,
    only_mine: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """장비에서 손으로 할 작업 목록(새 정책 위치·수정·비활성화·삭제·이동)."""
    device, changes, _, _ = await _ngf_plan(db, device_id, current_user.id, only_mine)
    ids = {c.target_policy_id for c in changes if c.target_policy_id}
    ids |= {(c.payload or {}).get("reference_policy_id") for c in changes} - {None}
    policies = {}
    if ids:
        rows = await db.execute(select(Policy).where(Policy.id.in_(list(ids))))
        policies = {p.id: p for p in rows.scalars()}
    rows = worklist_rows(changes, policies)
    if not rows:
        raise HTTPException(status_code=409, detail="수동으로 할 작업이 없습니다.")
    return _download(build_worklist_xlsx(rows), f"{device.name}_NGF_작업목록.xlsx")
