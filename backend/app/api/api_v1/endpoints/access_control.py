"""접속 IP 제한 설정 API (관리자 전용)."""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_admin
from app.core.config import settings as app_settings
from app.db.session import get_db
from app.models.ip_access_rule import IpAccessRule
from app.models.settings import Settings
from app.services import ip_access
from app.services.audit_log import log_activity

router = APIRouter()


class RuleIn(BaseModel):
    cidr: str
    description: str = ""


class AccessControlUpdate(BaseModel):
    enabled: bool
    rules: List[RuleIn] = Field(default_factory=list)


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _payload(enabled: bool, rows, my_ip: str | None) -> dict:
    return {
        "enabled": enabled,
        "rules": [
            {"cidr": r.cidr, "description": r.description or "", "created_by": r.created_by,
             "created_at": r.created_at.isoformat() if r.created_at else None}
            for r in rows
        ],
        "my_ip": my_ip,
        "emergency_disabled": bool(app_settings.IP_ACL_DISABLED),
        "max_rules": ip_access.MAX_RULES,
    }


@router.get("")
async def read_access_control(request: Request, db: AsyncSession = Depends(get_db), _=Depends(require_admin)):
    enabled, rows = await ip_access.load_config(db)
    return _payload(enabled, rows, _client_ip(request))


@router.get("/my-ip")
async def read_my_ip(request: Request, _=Depends(require_admin)):
    return {"ip": _client_ip(request)}


@router.put("")
async def update_access_control(
    body: AccessControlUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_admin),
):
    """켜짐 여부와 허용 목록 전체를 바꾼다. 켜는 경우 지금 접속한 IP가 목록에 걸리지 않으면 422(잠김 방지)."""
    try:
        rules = ip_access.normalize_rules(r.model_dump() for r in body.rules)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    my_ip = _client_ip(request)
    if body.enabled and not ip_access.is_allowed(my_ip, ip_access.to_networks(r["cidr"] for r in rules)):
        raise HTTPException(
            status_code=422,
            detail=f"지금 접속한 IP({my_ip or '알 수 없음'})가 허용 목록에 없어 저장하면 바로 접속이 막힙니다. "
                   "'내 IP 추가'로 넣은 뒤 저장하세요.",
        )

    old_enabled, old_rows = await ip_access.load_config(db)
    old_by_cidr = {r.cidr: r for r in old_rows}

    await db.execute(delete(IpAccessRule))
    for r in rules:
        prev = old_by_cidr.get(r["cidr"])
        db.add(IpAccessRule(
            cidr=r["cidr"], description=r["description"],
            # 그대로 남는 줄은 처음 등록한 사람·시각을 유지한다
            created_by=prev.created_by if prev else current_user.username,
            **({"created_at": prev.created_at} if prev else {}),
        ))
    setting = await db.get(Settings, ip_access.ENABLED_KEY)
    value = "true" if body.enabled else "false"
    if setting is None:
        db.add(Settings(key=ip_access.ENABLED_KEY, value=value, description="접속 IP 제한 사용 여부 (true/false)"))
    else:
        setting.value = value
    await db.commit()
    await ip_access.reload_state(db)

    new_cidrs = [r["cidr"] for r in rules]
    added = [c for c in new_cidrs if c not in old_by_cidr]
    removed = [c for c in old_by_cidr if c not in new_cidrs]
    parts = [f"사용: {'켜짐' if old_enabled else '꺼짐'} → {'켜짐' if body.enabled else '꺼짐'}",
             f"허용 목록 {len(old_rows)}줄 → {len(rules)}줄"]
    if added:
        parts.append("추가: " + ", ".join(added[:20]) + (f" 외 {len(added) - 20}개" if len(added) > 20 else ""))
    if removed:
        parts.append("삭제: " + ", ".join(removed[:20]) + (f" 외 {len(removed) - 20}개" if len(removed) > 20 else ""))
    await log_activity(
        db,
        title="접속 IP 제한 변경",
        message=" · ".join(parts) + f" — 수행자: {current_user.username} ({my_ip or '알 수 없음'})",
        type="warning",
        category="auth",
        user_id=current_user.id,
        username=current_user.username,
    )

    enabled, rows = await ip_access.load_config(db)
    return _payload(enabled, rows, my_ip)
