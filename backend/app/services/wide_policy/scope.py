"""원 정책의 허용 범위 로드와 통신 범위 판정."""

from bisect import bisect_right
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.policy import Policy
from app.models.policy_members import PolicyAddressMember, PolicyServiceMember
from app.models.service import Service
from app.models.service_group import ServiceGroup
from app.services.wide_policy.ipnum import merge_ranges
from app.services.wide_policy.types import Flow, PolicyScope

_FULL_IPV4 = (0, 2**32 - 1)


def _csv_set(value: Optional[str], lower: bool = False) -> Optional[set[str]]:
    items = {t.strip() for t in (value or "").split(",") if t.strip()}
    if lower:
        items = {t.lower() for t in items}
    if not items or any(t.lower() == "any" for t in items):
        return None
    return items


def _contains(ranges: list[tuple[int, int]], n: int) -> bool:
    i = bisect_right(ranges, (n, 2**64)) - 1
    return i >= 0 and ranges[i][0] <= n <= ranges[i][1]


async def load_policy_scope(db: AsyncSession, policy_id: int, vendor: str) -> PolicyScope:
    policy = await db.get(Policy, policy_id)
    if policy is None:
        raise ValueError(f"정책을 찾을 수 없습니다: {policy_id}")

    addr = {"source": [], "destination": []}
    unknown: list[str] = []
    rows = (await db.execute(
        select(PolicyAddressMember).where(PolicyAddressMember.policy_id == policy_id)
    )).scalars().all()
    for m in rows:
        if m.direction not in addr:
            continue
        if m.token_type == "ipv4_range" and m.ip_start is not None and m.ip_end is not None:
            addr[m.direction].append((int(m.ip_start), int(m.ip_end)))
        elif (m.token or "").strip().lower() == "any":
            # 인덱서는 any 주소를 범위로 바꾸지 못하고 unknown 토큰으로 남긴다.
            addr[m.direction].append(_FULL_IPV4)
        elif m.token and m.token not in unknown:
            unknown.append(m.token)

    services: dict[str, list[tuple[int, int]]] = {}
    service_any = False
    svc_rows = (await db.execute(
        select(PolicyServiceMember).where(PolicyServiceMember.policy_id == policy_id)
    )).scalars().all()
    for m in svc_rows:
        proto = (m.protocol or "").lower()
        if m.token_type == "any" or (m.token_type == "proto_port" and proto == "any"):
            service_any = True
        elif m.token_type == "proto_port" and proto and m.port_start is not None and m.port_end is not None:
            services.setdefault(proto, []).append((int(m.port_start), int(m.port_end)))
        elif m.token and m.token not in unknown:
            unknown.append(m.token)

    # 인덱서가 행 없이 버린 서비스 토큰(PA 기본 서비스 service-http 등)도 확인 불가로 알린다.
    # 행이 없으니 허용 범위에는 넣지 않는다(보수적). 장비의 서비스 객체·그룹 이름은 멤버로 풀렸으므로 제외.
    raw_svc = [t.strip() for t in (policy.service or "").split(",") if t.strip()]
    member_tokens = {m.token for m in svc_rows if m.token}
    leftover = [t for t in raw_svc if t.lower() not in ("any", "application-default") and t not in member_tokens]
    if leftover:
        known = set()
        for model in (Service, ServiceGroup):
            known.update((await db.execute(
                select(model.name).where(model.device_id == policy.device_id, model.name.in_(leftover))
            )).scalars().all())
        for t in leftover:
            if t not in known and t not in unknown:
                unknown.append(t)

    svc_tokens = {t.lower() for t in raw_svc}
    ngf = (vendor or "").lower() == "ngf"
    return PolicyScope(
        src=merge_ranges(addr["source"]),
        dst=merge_ranges(addr["destination"]),
        services={p: merge_ranges(r) for p, r in services.items()},
        service_any=service_any,
        service_tokens=[t for t in raw_svc if t.lower() != "application-default"],
        app_default="application-default" in svc_tokens,
        applications=_csv_set(policy.application, lower=True),
        from_zones=None if ngf else _csv_set(policy.from_zone),
        to_zones=None if ngf else _csv_set(policy.to_zone),
        unknown_tokens=unknown,
        rule_name=policy.rule_name or "",
        user=policy.user or "",
        log_setting=policy.log_setting or "",
        from_zone=policy.from_zone or "",
        to_zone=policy.to_zone or "",
    )


SERVICE_OUT_OF_SCOPE = "서비스 범위 밖"


def out_of_scope_reason(flow: Flow, scope: PolicyScope) -> Optional[str]:
    if not _contains(scope.src, flow.src_ip):
        return "출발지 범위 밖"
    if not _contains(scope.dst, flow.dst_ip):
        return "목적지 범위 밖"
    if not scope.app_default and not scope.service_any:
        if not _contains(scope.services.get(flow.protocol.lower(), []), flow.dst_port):
            return SERVICE_OUT_OF_SCOPE
    if scope.from_zones is not None and flow.src_zone and flow.src_zone not in scope.from_zones:
        return "존 범위 밖"
    if scope.to_zones is not None and flow.dst_zone and flow.dst_zone not in scope.to_zones:
        return "존 범위 밖"
    if scope.applications is not None and flow.application.lower() not in scope.applications:
        return "애플리케이션 범위 밖(그룹·필터 소속인지 확인 필요)"
    return None
