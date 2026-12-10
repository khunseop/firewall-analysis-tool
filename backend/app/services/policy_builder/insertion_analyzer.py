"""
신규(가상) 정책들을 지정된 위치(top/bottom/before/after)에 삽입했을 때
기존 활성 정책과 충돌(차단/가림)이 발생하는지 검증하고, 삽입 전/후 배치를 미리보기로 계산합니다.

DB에는 아무 것도 쓰지 않습니다 — `ImpactAnalyzer`(기존 정책 이동)와 달리 삽입 위치가
이미 확정되어 있으므로 "최대 안전 이동 위치"를 계산할 필요가 없고, 그 자리에 놓았을 때
충돌이 있는지/없는지만 판정하면 됩니다.
"""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import crud
from app.models.policy import Policy
from app.services.analysis import policy_overlap
from app.schemas.policy_builder import InsertionConflict, MoveTarget, PreviewRow
from app.services.policy_builder.virtual_policy import VirtualPolicy

CONTEXT_RADIUS = 4


async def load_policies_for_builder(db: AsyncSession, device_id: int, with_members: bool = True) -> List[Policy]:
    """
    정책 빌더용 — 비활성(enable=False) 정책까지 포함한 장비 전체 정책을 seq 순으로 조회한다.

    분석 엔진용 `load_active_policies_with_members`는 enable=True만 돌려주므로(트래픽에 영향을
    주는 정책만 비교하기 위함) 정책 빌더의 "배치 순서/기준 정책 위치"에는 쓸 수 없다 — 비활성
    정책도 장비의 룰 순서에는 존재하고, 사용자가 삭제·활성화·기준 정책으로 지정할 수 있다.
    충돌 판정만은 트래픽에 영향이 없는 비활성 정책을 제외하고 `p.enable`로 걸러 쓴다.
    `with_members=False`는 순서·표시만 필요한 호출부용 — 멤버 행은 정책 수의 수십 배라 읽는 데 대부분의 시간이 든다.
    """
    stmt = (
        select(Policy)
        .where(Policy.device_id == device_id, Policy.is_active == True)  # noqa: E712
        .order_by(Policy.seq)
    )
    if with_members:
        stmt = stmt.options(selectinload(Policy.address_members), selectinload(Policy.service_members))
    return list((await db.execute(stmt)).scalars().all())

# modify pending change의 payload 키(백엔드 필드명) -> 정책/그리드 표시 필드명.
# frontend PoliciesPage.tsx의 EDITABLE_FIELD_MAP과 반드시 동기화되어야 한다.
_MODIFY_FIELD_MAP = {
    "source": "source", "destination": "destination", "service": "service",
    "application": "application", "source_user": "user",
    "from_zone": "from_zone", "to_zone": "to_zone",
}


# 아래 세 정렬 함수는 모두 같은 문제를 푼다: 여러 건을 한 번에 등록/이동/수정할 때 프론트가
# `Promise.all`로 각 건의 POST 요청을 동시에 보내므로, DB id나 `created_at`(실제 INSERT 시각)은
# "완료된 네트워크 요청 순서"일 뿐 사용자가 의도한 순서와 다를 수 있다 — 같은 배치 안에서도
# 요청마다 서버 도착 시각이 밀리초 단위로 갈리기 때문에 `created_at`을 1차 정렬 기준으로 쓰면
# row_index는 동점(tie)일 때만 작동하는 무력한 2차 키가 되어 버려서 원래 문제가 그대로 재현된다.
# 그래서 `created_at` 대신, 한 번의 제출에서 모든 행이 공유하는 client_key의 타임스탬프
# (JS의 `const timestamp = Date.now()` — 배치 전체가 동일한 값을 씀)를 1차 키로 쓴다. 이 값은
# 네트워크 완료 순서와 무관하게 배치 단위로만 달라지므로, 완료 순서가 뒤바뀌어도 정렬에
# 영향을 주지 않는다.

def _trailing_int(client_key: str, index: int = -1) -> Optional[int]:
    """client_key를 '-'로 나눈 뒤 지정한 위치의 토큰을 정수로 파싱한다(실패 시 None)."""
    parts = (client_key or "").split("-")
    if not parts:
        return None
    try:
        return int(parts[index])
    except (ValueError, IndexError):
        return None


def sort_create_changes(create_changes: list) -> list:
    """create 유형 대기중 변경사항을 사용자가 실제로 붙여넣은 순서로 정렬한다.

    client_key가 `draft-{row_index}-{timestamp}`(붙여넣기 배치) 또는 `draft-form-{timestamp}`
    (단건 폼) 형식이라 마지막 토큰이 항상 배치 공통 timestamp다. 이를 1차 키로, payload에 남아있는
    붙여넣기 시점 순번(`row_index`)을 배치 내 2차 키로 쓴다. client_key를 파싱할 수 없는 예외적인
    경우에만 DB id로 폴백한다.
    """
    def key(c):
        timestamp = _trailing_int(c.client_key)
        row_index = (c.payload or {}).get("row_index", 0)
        return (timestamp, row_index) if timestamp is not None else (c.id, row_index)
    return sorted(create_changes, key=key)


def sort_move_changes(move_changes: list) -> list:
    """move 유형 대기중 변경사항을 사용자가 선택한 순서로 정렬한다.

    같은 위치로 이동하는 건들끼리는 상대 순서가 그대로 최종 배치 순서가 되므로(먼저 실행된
    "move ... before X"부터 차례로 X 앞에 쌓인다), client_key(`move-{policyId}-{timestamp}`)의
    마지막 토큰인 배치 공통 timestamp를 1차 키로, 프론트가 payload에 남긴 선택 순번
    (`batch_index`)을 배치 내 2차 키로 쓴다.
    """
    def key(c):
        timestamp = _trailing_int(c.client_key)
        batch_index = (c.payload or {}).get("batch_index", 0)
        return (timestamp, batch_index) if timestamp is not None else (c.id, batch_index)
    return sorted(move_changes, key=key)


def sort_modify_changes(modify_changes: list) -> list:
    """modify 유형 대기중 변경사항을 사용자가 붙여넣은 순서로 정렬한다.

    modify의 payload는 필드별 diff(`{added, removed}`)만 담는 범용 구조라 별도 순번 키를
    추가하면 이를 그대로 순회하는 CLI 생성 로직이 깨지므로, client_key
    (`bulk-modify-...-{timestamp}-{row_index}`) 끝의 두 토큰(배치 공통 timestamp, 배치 내
    row_index)을 파싱해 쓴다.
    """
    def key(c):
        timestamp = _trailing_int(c.client_key, -2)
        row_index = _trailing_int(c.client_key, -1)
        if timestamp is None or row_index is None:
            return (c.id, 0)
        return (timestamp, row_index)
    return sorted(modify_changes, key=key)


def _resolve_insertion_index(real_policies: list, move_target: MoveTarget) -> int:
    if move_target.position == "top":
        return 0
    if move_target.position == "bottom":
        return len(real_policies)

    if move_target.reference_policy_id is None:
        raise ValueError("before/after 위치에는 기준 정책(reference_policy_id)이 필요합니다.")
    idx = next((i for i, p in enumerate(real_policies) if p.id == move_target.reference_policy_id), None)
    if idx is None:
        raise ValueError(f"기준 정책 ID {move_target.reference_policy_id}를 찾을 수 없습니다 (장비 정책 중에 없음).")
    return idx if move_target.position == "before" else idx + 1


def _to_preview_row(policy, is_new: bool = False) -> PreviewRow:
    return PreviewRow(id=policy.id, rule_name=policy.rule_name, action=policy.action, seq=getattr(policy, "seq", None), is_new=is_new)


def _find_conflicts(real_policies: list, virtual_policies: List[VirtualPolicy], insertion_index: int) -> List[InsertionConflict]:
    conflicts: List[InsertionConflict] = []

    for vp in virtual_policies:
        # 위쪽: 삽입 지점에서 가까운 순서로 스캔 — 허용(vp) 정책이 위쪽 거부 정책에 막히는 경우
        for i in range(insertion_index - 1, -1, -1):
            policy = real_policies[i]
            if policy.action == "deny" and vp.action == "allow" and policy_overlap.policies_overlap(vp, policy):
                details = policy_overlap.overlap_details(vp, policy)
                conflicts.append(InsertionConflict(
                    rule_name=vp.rule_name,
                    conflict_type="blocking",
                    conflicting_policy_id=policy.id,
                    conflicting_policy_name=policy.rule_name,
                    reason=(
                        f"신규 허용 정책 '{vp.rule_name}'이 기존 거부 정책 '{policy.rule_name}'(seq {policy.seq}) 뒤에 위치해 "
                        f"차단됩니다. ({policy_overlap.describe_overlap(details)})"
                    ),
                ))
                break

        # 아래쪽: 삽입 지점에서 가까운 순서로 스캔 — 신규 정책이 아래쪽 기존 정책을 가리는 경우
        for i in range(insertion_index, len(real_policies)):
            policy = real_policies[i]
            is_shadowing_case = (
                (vp.action == "deny" and policy.action == "allow")
                or (vp.action == "allow" and policy.action == "allow")
            )
            if is_shadowing_case and policy_overlap.policies_overlap(vp, policy):
                details = policy_overlap.overlap_details(vp, policy)
                conflicts.append(InsertionConflict(
                    rule_name=vp.rule_name,
                    conflict_type="shadowing",
                    conflicting_policy_id=policy.id,
                    conflicting_policy_name=policy.rule_name,
                    reason=(
                        f"신규 정책 '{vp.rule_name}'이 기존 정책 '{policy.rule_name}'(seq {policy.seq})보다 먼저 평가되어 "
                        f"그 효과를 가릴 수 있습니다. ({policy_overlap.describe_overlap(details)})"
                    ),
                ))
                break

    return conflicts


def _build_previews(real_policies: list, virtual_policies: List[VirtualPolicy], insertion_index: int) -> Tuple[List[PreviewRow], List[PreviewRow]]:
    before_lo = max(0, insertion_index - CONTEXT_RADIUS)
    before_hi = min(len(real_policies), insertion_index + CONTEXT_RADIUS)
    preview_before = [_to_preview_row(p) for p in real_policies[before_lo:before_hi]]

    combined = (
        [_to_preview_row(p) for p in real_policies[:insertion_index]]
        + [_to_preview_row(vp, is_new=True) for vp in virtual_policies]
        + [_to_preview_row(p) for p in real_policies[insertion_index:]]
    )
    after_lo = max(0, insertion_index - CONTEXT_RADIUS)
    after_hi = min(len(combined), insertion_index + len(virtual_policies) + CONTEXT_RADIUS)
    preview_after = combined[after_lo:after_hi]

    return preview_before, preview_after


async def analyze_insertion(
    db: AsyncSession,
    device_id: int,
    virtual_policies: List[VirtualPolicy],
    move_target: MoveTarget,
    exclude_policy_ids: Optional[set] = None,
    policies: Optional[list] = None,
) -> Tuple[List[InsertionConflict], List[PreviewRow], List[PreviewRow], List[str]]:
    """
    삽입 지점 충돌 판정 + 삽입 전/후 미리보기(±4 컨텍스트 윈도우)를 계산합니다.
    reference_policy_id를 찾지 못하면 ValueError를 발생시킵니다(호출부에서 400으로 변환).

    `exclude_policy_ids`: 기존 정책을 "이동"시킬 때, 그 정책 자신을 real_policies에서 제외하기
    위한 용도(자기 자신과의 충돌 오탐 방지, `wrap_existing_policy_as_virtual` 참고).
    `policies`: 호출부가 이미 읽은 `load_policies_for_builder` 결과 — 여러 건을 분석할 때 장비 전체
    정책(멤버 포함)을 건마다 다시 읽지 않게 한다. 읽기 전용으로만 쓴다.
    """
    all_policies = policies if policies is not None else await load_policies_for_builder(db, device_id)
    if exclude_policy_ids:
        all_policies = [p for p in all_policies if p.id not in exclude_policy_ids]
    # 삽입 위치는 비활성 정책을 포함한 장비 전체 순서로 계산한다(기준 정책이 비활성일 수 있음).
    insertion_index = _resolve_insertion_index(all_policies, move_target)

    # 충돌 판정은 트래픽에 영향을 주는 활성 정책끼리만 — 인덱스도 활성 목록 기준으로 환산한다.
    enabled_policies = [p for p in all_policies if p.enable]
    enabled_insertion_index = sum(1 for p in all_policies[:insertion_index] if p.enable)
    conflicts = _find_conflicts(enabled_policies, virtual_policies, enabled_insertion_index)
    preview_before, preview_after = _build_previews(all_policies, virtual_policies, insertion_index)

    warnings = [
        "신규 정책끼리는 서로 충돌 여부를 검사하지 않습니다 (입력한 순서를 그대로 신뢰합니다).",
    ]

    return conflicts, preview_before, preview_after, warnings


def _resolve_insertion_index_dict(items: List[Dict[str, Any]], move_target: MoveTarget) -> int:
    """`_resolve_insertion_index`와 동일한 규칙을 dict 리스트(id 키)에 대해 적용한다."""
    if move_target.position == "top":
        return 0
    if move_target.position == "bottom":
        return len(items)
    if move_target.reference_policy_id is None:
        raise ValueError("before/after 위치에는 기준 정책(reference_policy_id)이 필요합니다.")
    idx = next((i for i, it in enumerate(items) if it["id"] == move_target.reference_policy_id), None)
    if idx is None:
        raise ValueError(f"기준 정책 ID {move_target.reference_policy_id}를 찾을 수 없습니다 (장비 정책 중에 없음).")
    return idx if move_target.position == "before" else idx + 1


def _policy_to_item(p) -> Dict[str, Any]:
    return {
        "id": p.id, "device_id": p.device_id, "rule_name": p.rule_name, "action": p.action,
        "seq": p.seq, "source": p.source, "destination": p.destination, "service": p.service,
        "application": p.application, "from_zone": p.from_zone, "to_zone": p.to_zone,
        "user": p.user, "description": p.description, "log_setting": p.log_setting,
        "enable": p.enable, "security_profile": p.security_profile, "category": p.category,
        "last_hit_date": p.last_hit_date, "hit_count": p.hit_count, "is_active": p.is_active,
        "last_seen_at": p.last_seen_at, "vsys": p.vsys, "pending_status": None,
    }


def _create_payload_to_item(change, device_id: int) -> Dict[str, Any]:
    payload = change.payload or {}
    return {
        "id": -change.id, "device_id": device_id,
        "rule_name": payload.get("rule_name", ""), "action": payload.get("rule_action", "allow"),
        "seq": None, "source": payload.get("source", ""), "destination": payload.get("destination", ""),
        "service": payload.get("service", ""), "application": payload.get("application") or None,
        "from_zone": payload.get("from_zone") or None, "to_zone": payload.get("to_zone") or None,
        "user": payload.get("source_user") or None, "description": payload.get("description") or None,
        "log_setting": payload.get("log_setting") or None, "enable": not payload.get("disabled", False),
        "security_profile": None, "category": None, "last_hit_date": None, "hit_count": None,
        "is_active": True, "last_seen_at": None, "pending_status": "new",
    }


def _apply_modify_overlay(item: Dict[str, Any], payload: Dict[str, Any]) -> None:
    for backend_field, diff in (payload or {}).items():
        grid_field = _MODIFY_FIELD_MAP.get(backend_field)
        if grid_field is None:
            continue
        current = str(item.get(grid_field) or "")
        tokens = [t.strip() for t in current.split(",") if t.strip()]
        removed = set((diff or {}).get("removed") or [])
        kept = [t for t in tokens if t not in removed]
        added = [t for t in (diff or {}).get("added") or [] if t not in kept]
        item[grid_field] = ",".join(kept + added)


async def build_full_order(db: AsyncSession, device_id: int) -> List[Dict[str, Any]]:
    """
    Policies 편집모드 그리드에 표시할, 대기중 변경사항(생성/수정/삭제/이동)을 모두 적용한
    최종 정책 순서를 계산한다. `/plan`이 CLI를 생성할 때 쓰는 것과 동일한 위치 계산
    (`_resolve_insertion_index`)을 재사용해 화면과 실제 CLI 생성 결과가 어긋나지 않도록 한다.

    이동은 사용자가 선택/제출한 순서(id순이 아니라 `sort_move_changes` 기준)대로 순차 적용한다 —
    기준 정책은 항상 실제 정책(스키마상 reference_policy_id는 DB에 이미 존재하는 정책만 허용)
    이므로, 이전 이동으로 다른 항목의 위치가 바뀌어도 기준 정책 자체의 상대적 위치 계산에는
    영향이 없다. 단, `/plan`은 각 이동을 매번 "원본 조회 결과"에서 독립적으로 계산하는 반면
    여기서는 누적된 작업 리스트에 순차 적용한다는 차이가 있다 — 같은 기준 정책을 향해 여러 건을
    동시에 이동하는 드문 경우에만 화면 표시 순서가 실제 CLI 실행 순서와 미세하게 다를 수 있다.

    신규 생성(create)행은 (기존 `/plan`과 동일하게) payload의 (position, reference_policy_id)가
    같은 것끼리 배치로 묶어 각 배치의 목표 위치에 독립적으로 삽입한다 — 서로 다른 시점에 다른
    기준 정책으로 생성한 배치끼리는 서로의 위치를 강제하지 않는다.
    """
    real_policies = await load_policies_for_builder(db, device_id, with_members=False)
    changes = await crud.pending_policy_change.get_by_device(db, device_id)

    items: List[Dict[str, Any]] = [_policy_to_item(p) for p in real_policies]
    by_id = {item["id"]: item for item in items}

    move_changes = sort_move_changes([c for c in changes if c.change_type == "move" and c.target_policy_id is not None])
    create_changes = sort_create_changes([c for c in changes if c.change_type == "create"])
    modify_changes = sort_modify_changes([c for c in changes if c.change_type == "modify" and c.target_policy_id is not None])
    delete_ids = {c.target_policy_id for c in changes if c.change_type == "delete" and c.target_policy_id is not None}

    for c in modify_changes:
        item = by_id.get(c.target_policy_id)
        if item is not None:
            _apply_modify_overlay(item, c.payload or {})
            item["pending_status"] = item.get("pending_status") or "modified"

    # 같은 정책에 disable 변경이 여러 건이면 마지막(id가 큰) 것만 유효하다.
    for c in sorted((c for c in changes if c.change_type == "disable" and c.target_policy_id is not None), key=lambda c: c.id):
        item = by_id.get(c.target_policy_id)
        if item is not None:
            item["enable"] = not (c.payload or {}).get("disabled", True)
            item["pending_status"] = item.get("pending_status") or "modified"

    for policy_id in delete_ids:
        item = by_id.get(policy_id)
        if item is not None:
            item["pending_status"] = "deleted"

    for c in move_changes:
        item = by_id.get(c.target_policy_id)
        if item is None or item["pending_status"] == "deleted":
            continue
        move_target = MoveTarget(
            position=(c.payload or {}).get("position", "bottom"),
            reference_policy_id=(c.payload or {}).get("reference_policy_id"),
        )
        try:
            items.remove(item)
            idx = _resolve_insertion_index_dict(items, move_target)
        except ValueError:
            items.append(item)
            continue
        items.insert(idx, item)
        item["pending_status"] = "moved"

    batch_order: List[Tuple[str, Optional[int]]] = []
    batches: Dict[Tuple[str, Optional[int]], list] = {}
    for c in create_changes:
        payload = c.payload or {}
        key = (payload.get("position", "bottom"), payload.get("reference_policy_id"))
        if key not in batches:
            batches[key] = []
            batch_order.append(key)
        batches[key].append(c)

    for key in batch_order:
        position, reference_policy_id = key
        move_target = MoveTarget(position=position, reference_policy_id=reference_policy_id)
        try:
            insert_idx = _resolve_insertion_index_dict(items, move_target)
        except ValueError:
            insert_idx = len(items)
        new_items = [_create_payload_to_item(c, device_id) for c in batches[key]]
        items[insert_idx:insert_idx] = new_items

    return items
