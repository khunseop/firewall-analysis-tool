"""정책 신청 사전 검토.

출발지·목적지·서비스 조합마다, 장비별로 그 트래픽을 통째로 포함하는 정책 중 가장 위(순서가 빠른)
정책을 찾는다. 방화벽은 위에서부터 처음 맞는 정책 하나로 판단하므로 그 정책의 동작이 곧 결과다.
포함하는 정책이 없는 장비에는 일부만 겹치는 허용 정책을 참고로 붙인다(기존 정책을 넓혀 쓸지 판단용).

존(zone)은 알 수 없으므로 따지지 않는다 — 결과에 정책의 존을 함께 보여 주고 사람이 확인한다.
"""
from collections import defaultdict
from itertools import product
from typing import List, Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models
from app.crud.crud_policy import _name_list_exact_clause, _svc_token
from app.models.policy import Policy
from app.services.normalize import parse_ipv4_numeric

MAX_COMBOS = 50
PARTIAL_PER_DEVICE = 3
ALLOW_ACTIONS = {"allow", "accept", "permit", "pass"}
_ANY_LIKE = {"", "any"}


def _split(values: List[str]) -> List[str]:
    out = []
    for v in values or []:
        out.extend(x.strip() for x in v.replace("\n", ",").split(",") if x.strip())
    return out


def _addr_clause(device_ids, direction: str, start: int, end: int, cover: bool):
    """정책의 출발지/목적지가 [start, end]를 통째로 포함(cover) 또는 일부라도 겹침."""
    M = models.PolicyAddressMember
    rng = and_(M.ip_start <= start, M.ip_end >= end) if cover else and_(M.ip_start <= end, M.ip_end >= start)
    sub = select(M.policy_id).where(M.device_id.in_(device_ids), M.direction == direction, rng)
    col = Policy.source if direction == "source" else Policy.destination
    # 주소 any는 인덱스에 행이 없다 — 이름으로 판정
    return or_(Policy.id.in_(sub), _name_list_exact_clause(col, ["any"]))


def _svc_clause(device_ids, proto: Optional[str], start: int, end: int, cover: bool):
    M = models.PolicyServiceMember
    rng = and_(M.port_start <= start, M.port_end >= end) if cover else and_(M.port_start <= end, M.port_end >= start)
    allowed = ["any"] if proto == "any" else ([proto, "any"] if proto else ["tcp", "udp", "any"])
    sub = select(M.policy_id).where(M.device_id.in_(device_ids), M.protocol.in_(allowed), rng)
    return or_(
        Policy.id.in_(sub),
        _name_list_exact_clause(Policy.service, ["any", "application-default"]),
    )


def _needs_check(p: Policy) -> List[str]:
    reasons = []
    if (p.application or "").strip().lower() not in _ANY_LIKE:
        reasons.append(f"애플리케이션이 지정됨({p.application}) — 그 애플리케이션 트래픽에만 맞음")
    if (p.user or "").strip().lower() not in _ANY_LIKE:
        reasons.append(f"사용자가 지정됨({p.user}) — 그 사용자에게만 맞음")
    if "application-default" in (p.service or "").lower():
        reasons.append("서비스가 application-default — 애플리케이션 기본 포트인지 확인 필요")
    return reasons


def _brief(p: Policy) -> dict:
    return {
        "id": p.id, "device_id": p.device_id, "vsys": p.vsys, "seq": p.seq,
        "rule_name": p.rule_name, "action": p.action,
        "from_zone": p.from_zone, "to_zone": p.to_zone,
        "source": p.source, "destination": p.destination, "service": p.service,
        "application": p.application, "user": p.user,
        "needs_check": _needs_check(p),
    }


def _is_allow(action: Optional[str]) -> bool:
    return (action or "").strip().lower() in ALLOW_ACTIONS


async def _query(db, device_ids, src, dst, svc, cover: bool, allow_only: bool = False):
    stmt = select(Policy).where(
        Policy.device_id.in_(device_ids),
        Policy.is_active == True,  # noqa: E712
        Policy.enable.is_not(False),
        _addr_clause(device_ids, "source", *src, cover),
        _addr_clause(device_ids, "destination", *dst, cover),
        _svc_clause(device_ids, *svc, cover),
    ).order_by(Policy.device_id, Policy.vsys, Policy.seq, Policy.id)
    rows = (await db.execute(stmt)).scalars().all()
    if allow_only:
        rows = [p for p in rows if _is_allow(p.action)]
    by_dev = defaultdict(list)
    for p in rows:
        by_dev[p.device_id].append(p)
    return by_dev


async def check_request(
    db: AsyncSession, device_ids: List[int], sources: List[str], destinations: List[str], services: List[str],
) -> dict:
    srcs, dsts, svcs = _split(sources), _split(destinations), _split(services) or ["any"]
    invalid = []
    parsed_src, parsed_dst, parsed_svc = [], [], []
    for vals, out in ((srcs, parsed_src), (dsts, parsed_dst)):
        for v in vals:
            _, s, e = parse_ipv4_numeric(v)
            if s is None or e is None:
                invalid.append(v)
            else:
                out.append((v, (s, e)))
    for v in svcs:
        t = _svc_token(v)
        if t is None:
            invalid.append(v)
        else:
            parsed_svc.append((v, t))

    combos = list(product(parsed_src, parsed_dst, parsed_svc))
    truncated = len(combos) > MAX_COMBOS
    combos = combos[:MAX_COMBOS]

    names = {}
    if device_ids and combos:
        rows = await db.execute(select(models.Device.id, models.Device.name).where(models.Device.id.in_(device_ids)))
        names = dict(rows.all())

    out = []
    for (src_txt, src), (dst_txt, dst), (svc_txt, svc) in combos:
        cover = await _query(db, device_ids, src, dst, svc, cover=True)
        missing = [d for d in device_ids if d not in cover]
        partial = await _query(db, missing, src, dst, svc, cover=False, allow_only=True) if missing else {}
        results = []
        for d in device_ids:
            hits = cover.get(d, [])
            first = hits[0] if hits else None
            results.append({
                "device_id": d,
                "device_name": names.get(d, str(d)),
                "status": "none" if first is None else ("allow" if _is_allow(first.action) else "deny"),
                "policy": _brief(first) if first else None,
                "more_matches": max(len(hits) - 1, 0),
                "partial": [_brief(p) for p in partial.get(d, [])[:PARTIAL_PER_DEVICE]],
            })
        out.append({"source": src_txt, "destination": dst_txt, "service": svc_txt, "results": results})

    return {"combos": out, "invalid": invalid, "truncated": truncated}
