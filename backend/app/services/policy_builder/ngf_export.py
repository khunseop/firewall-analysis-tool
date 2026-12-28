"""NGF 편집모드: 변경 계획을 정책 배치파일 후보(새 정책)와 수동 작업 목록(그 밖의 변경)으로 바꾼다.

배치파일 생성 자체는 wide_policy.ngf_batch를 쓴다. 기존 정책 수정·삭제·비활성화·이동은 배치로 하지 않고
작업 목록으로만 준다(장비가 기존 정책을 무엇으로 찾는지 확인 전).
"""
import io

from openpyxl import Workbook

from app.services.policy_builder.insertion_analyzer import (
    sort_create_changes,
    sort_modify_changes,
    sort_move_changes,
)
from app.services.wide_policy.ngf_batch import _append

WORKLIST_HEADER = ["순번", "작업", "정책", "내용"]
FIELD_LABELS = {
    "source": "출발지", "destination": "목적지", "service": "서비스", "from_zone": "출발지존",
    "to_zone": "목적지존", "source_user": "사용자", "application": "애플리케이션", "description": "설명",
    "rule_action": "액션", "log_setting": "로그 설정",
}
MANUAL_TYPES = ("modify", "disable", "delete", "move")


def _split(v) -> list[str]:
    return [t.strip() for t in str(v or "").split(",") if t.strip()]


def create_candidates(create_changes: list) -> list[dict]:
    """정렬된 create 변경 → ngf_batch 후보 dict."""
    out = []
    for c in create_changes:
        p = c.payload or {}
        out.append({
            "name": p.get("rule_name", ""),
            "action": p.get("rule_action") or "allow",
            "disabled": bool(p.get("disabled")),
            "from_zone": p.get("from_zone") or "",
            "to_zone": p.get("to_zone") or "",
            "sources": _split(p.get("source")),
            "destinations": _split(p.get("destination")),
            "services": _split(p.get("service")),
        })
    return out


def _label(p) -> str:
    """장비에서 정책을 찾을 수 있게 정책명과 NGF 정책 ID를 같이 적는다."""
    rule_id = getattr(p, "rule_id", None)
    return f"{p.rule_name} (ID {rule_id})" if rule_id else p.rule_name


def _where(position: str, ref_id, policies_by_id: dict) -> str:
    ref = policies_by_id.get(ref_id)
    ref_name = _label(ref) if ref else f"(정책 #{ref_id})"
    return {
        "top": "맨 위",
        "bottom": "맨 아래",
        "before": f"{ref_name} 앞",
        "after": f"{ref_name} 뒤",
    }.get(position or "bottom", "맨 아래")


def _policy_name(c, policies_by_id: dict) -> str:
    p = policies_by_id.get(c.target_policy_id)
    return _label(p) if p else f"(정책 #{c.target_policy_id})"


def worklist_rows(changes: list, policies_by_id: dict) -> list[list]:
    """수동 작업 목록. 순서: 새 정책 위치 → 수정 → 비활성화/활성화 → 삭제 → 이동."""
    rows: list[list] = []

    def add(kind: str, target: str, text: str) -> None:
        rows.append([len(rows) + 1, kind, target, text])

    for c in sort_create_changes([c for c in changes if c.change_type == "create"]):
        p = c.payload or {}
        add("새 정책 위치", p.get("rule_name", ""),
            f"{_where(p.get('position'), p.get('reference_policy_id'), policies_by_id)}에 배치")
    for c in sort_modify_changes([c for c in changes if c.change_type == "modify"]):
        parts = []
        for field, diff in (c.payload or {}).items():
            label = FIELD_LABELS.get(field, field)
            if (diff or {}).get("added"):
                parts.append(f"{label} 추가: {', '.join(diff['added'])}")
            if (diff or {}).get("removed"):
                parts.append(f"{label} 삭제: {', '.join(diff['removed'])}")
        add("수정", _policy_name(c, policies_by_id), " / ".join(parts))
    for c in [c for c in changes if c.change_type == "disable"]:
        disabled = bool((c.payload or {}).get("disabled"))
        add("비활성화" if disabled else "활성화", _policy_name(c, policies_by_id), "")
    for c in [c for c in changes if c.change_type == "delete"]:
        add("삭제", _policy_name(c, policies_by_id), "")
    for c in sort_move_changes([c for c in changes if c.change_type == "move"]):
        p = c.payload or {}
        add("이동", _policy_name(c, policies_by_id),
            f"{_where(p.get('position'), p.get('reference_policy_id'), policies_by_id)}로 이동")
    return rows


def build_worklist_xlsx(rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "작업 목록"
    _append(ws, WORKLIST_HEADER)
    for r in rows:
        _append(ws, r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
