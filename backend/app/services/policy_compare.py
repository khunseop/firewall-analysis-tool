"""정책 비교 — 정책 A와 정책 B(1개 이상)를 필드별로 맞대 A에만 / 공통 / B에만으로 나눈다.

판정(좋다/나쁘다)은 하지 않고 차이만 계산한다. B가 여러 개면 B 전체를 합친 것과 A를 비교하며,
각 차이가 B 중 어느 정책에서 왔는지(sources)를 함께 돌려준다.
"""
import ipaddress
from collections import defaultdict
from types import SimpleNamespace
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from sqlalchemy import select

from app.models.policy import Policy
from app.services.policy_builder.insertion_analyzer import (
    _apply_modify_overlay, _create_payload_to_item, _policy_to_item, sort_modify_changes,
)
from app.services.policy_builder.member_resolver import GROUP_MARKER_PREFIX, compute_policy_member_rows
from app.services.policy_indexer import Resolver

Range = Tuple[int, int]

IP_ANY: Range = (0, 4294967295)
PORT_ANY: Range = (0, 65535)


# ─── 순수 함수 ────────────────────────────────────────────────────────────────

def split_values(text: Optional[str]) -> List[str]:
    """콤마 구분 문자열 → 값 목록(공백 제거, 빈 값 제거, 순서 유지, 중복 제거)."""
    seen: Dict[str, None] = {}
    for v in (text or "").split(","):
        v = v.strip()
        if v:
            seen.setdefault(v, None)
    return list(seen)


def diff_values(a: List[str], b_by_policy: Dict[int, List[str]]) -> dict:
    """값 집합 비교. common/only_b 항목에는 그 값을 가진 B 정책 id(sources)를 붙인다."""
    a_set = set(a)
    sources: Dict[str, List[int]] = {}
    for pid, values in b_by_policy.items():
        for v in values:
            sources.setdefault(v, [])
            if pid not in sources[v]:
                sources[v].append(pid)
    return {
        "only_a": [v for v in a if v not in sources],
        "common": [{"value": v, "sources": s} for v, s in sources.items() if v in a_set],
        "only_b": [{"value": v, "sources": s} for v, s in sources.items() if v not in a_set],
    }


def _merge(ranges: Iterable[Range]) -> List[Range]:
    out: List[Range] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def diff_ranges(a: List[Range], b_by_policy: Dict[int, List[Range]]) -> dict:
    """숫자 범위 비교. 경계마다 잘라 각 조각이 A에 있는지, 어느 B 정책에 있는지 구한 뒤
    분류(A에만/공통/B에만)와 출처가 같은 인접 조각을 합친다."""
    events: Dict[int, List[Tuple[str, Optional[int], int]]] = defaultdict(list)
    for s, e in _merge(a):
        events[s].append(("a", None, 1))
        events[e + 1].append(("a", None, -1))
    for pid, ranges in b_by_policy.items():
        for s, e in _merge(ranges):
            events[s].append(("b", pid, 1))
            events[e + 1].append(("b", pid, -1))

    a_depth = 0
    b_depth: Dict[int, int] = defaultdict(int)
    pieces: List[Tuple[str, Tuple[int, ...], Range]] = []
    points = sorted(events)
    for i, p in enumerate(points):
        for kind, pid, delta in events[p]:
            if kind == "a":
                a_depth += delta
            else:
                b_depth[pid] += delta
        if i + 1 == len(points):
            break
        srcs = tuple(pid for pid in b_by_policy if b_depth[pid] > 0)  # B 입력 순서 유지
        if not a_depth and not srcs:
            continue
        kind = "common" if a_depth and srcs else ("only_a" if a_depth else "only_b")
        seg = (p, points[i + 1] - 1)
        if pieces and pieces[-1][0] == kind and pieces[-1][1] == srcs and pieces[-1][2][1] + 1 == seg[0]:
            pieces[-1] = (kind, srcs, (pieces[-1][2][0], seg[1]))
        else:
            pieces.append((kind, srcs, seg))

    return {
        "only_a": [r for k, _, r in pieces if k == "only_a"],
        "common": [{"range": r, "sources": list(s)} for k, s, r in pieces if k == "common"],
        "only_b": [{"range": r, "sources": list(s)} for k, s, r in pieces if k == "only_b"],
    }


def format_ip_range(start: int, end: int) -> str:
    """단일 IP / 정렬된 CIDR / a-b. 전체 범위는 any."""
    if (start, end) == IP_ANY:
        return "any"
    a, b = ipaddress.IPv4Address(start), ipaddress.IPv4Address(end)
    if start == end:
        return str(a)
    nets = list(ipaddress.summarize_address_range(a, b))
    return str(nets[0]) if len(nets) == 1 else f"{a}-{b}"


def format_port_range(proto: str, start: int, end: int) -> str:
    if (start, end) == PORT_ANY:
        return f"{proto}/any"
    return f"{proto}/{start}" if start == end else f"{proto}/{start}-{end}"


# ─── 정책 비교 진입점 ─────────────────────────────────────────────────────────

FIELDS = [
    ("source", "출발지"), ("destination", "목적지"), ("service", "서비스"),
    ("application", "애플리케이션"), ("user", "사용자"),
    ("from_zone", "출발 존"), ("to_zone", "목적 존"), ("action", "액션"),
]
RANGE_FIELDS = {"source", "destination", "service"}


async def _load_resolver_maps(db: AsyncSession, device_id: int, changes) -> tuple:
    """장비 객체 + 대기 중인 신규 객체(new_object)로 이름 → 멤버 맵을 만든다(색인과 같은 Resolver)."""
    objs = list(await crud.network_object.get_network_objects_by_device(db, device_id=device_id))
    grps = list(await crud.network_group.get_network_groups_by_device(db, device_id=device_id))
    svcs = list(await crud.service.get_services_by_device(db, device_id=device_id))
    svc_grps = list(await crud.service_group.get_service_groups_by_device(db, device_id=device_id))
    for c in changes:
        if c.change_type != "new_object":
            continue
        o = c.payload or {}
        if o.get("object_kind") == "address" and o.get("ip_address"):
            objs.append(SimpleNamespace(name=o["name"], ip_address=o["ip_address"]))
        elif o.get("object_kind") == "service" and o.get("protocol") and o.get("port"):
            svcs.append(SimpleNamespace(name=o["name"], protocol=o["protocol"], port=o["port"]))
    addr_map, svc_map = Resolver().pre_resolve_objects(objs, grps, svcs, svc_grps)
    # 범위로 못 푸는 주소(FQDN 등)는 값만으로는 어느 객체인지 알기 어려워 값 → 객체명을 함께 돌려준다.
    names_by_value: Dict[str, List[str]] = defaultdict(list)
    for o in objs:
        if o.ip_address and o.name != o.ip_address:
            names_by_value[o.ip_address].append(o.name)
    return addr_map, svc_map, names_by_value


def _unresolved_label(value: str, names_by_value: Dict[str, List[str]]) -> str:
    names = sorted(set(names_by_value.get(value, [])))
    return f"{', '.join(names)} ({value})" if names else value


def _resolve_policy(item: dict, addr_map, svc_map, port_cache, names_by_value=None) -> dict:
    """정책 1건 → {"source"|"destination": (범위, 미해석), "service": ({proto: 범위}, 미해석)}"""
    addr_rows, svc_rows = compute_policy_member_rows(
        item.get("source") or "", item.get("destination") or "", item.get("service") or "",
        addr_map, svc_map, port_cache,
    )
    out = {}
    for direction in ("source", "destination"):
        ranges, unresolved = [], []
        for r in addr_rows:
            if r["direction"] != direction:
                continue
            if r.get("ip_start") is not None:
                ranges.append((r["ip_start"], r["ip_end"]))
            elif (r.get("token") or "").lower() == "any":
                ranges.append(IP_ANY)
            else:
                unresolved.append(_unresolved_label(r["token"], names_by_value or {}))
        out[direction] = (ranges, sorted(set(unresolved)))

    by_proto: Dict[str, List[Range]] = defaultdict(list)
    unresolved = [r["token"] for r in svc_rows if r.get("port_start") is None]
    for r in svc_rows:
        if r.get("port_start") is None:
            continue
        protos = ("tcp", "udp") if r.get("protocol") in (None, "any") else (r["protocol"],)
        for proto in protos:
            by_proto[proto].append((r["port_start"], r["port_end"]))
    # application-default나 그룹 안의 포트 없는 서비스(ICMP 등)처럼 아무 행도 만들지 않고 빠지는
    # 멤버도 미해석으로 남긴다 — 그룹을 펼친 멤버 중 행을 만든 토큰을 뺀 나머지.
    produced = {r["token"] for r in svc_rows}
    for name in split_values(item.get("service")):
        for m in svc_map.get(name, {name}):
            if m and not m.startswith(GROUP_MARKER_PREFIX) and m not in produced:
                unresolved.append(m)
    out["service"] = (by_proto, sorted(set(unresolved)))
    return out


def _with_sources(diff: dict, fmt) -> dict:
    return {
        "only_a": [fmt(r) for r in diff["only_a"]],
        "common": [{"value": fmt(x["range"]), "sources": x["sources"]} for x in diff["common"]],
        "only_b": [{"value": fmt(x["range"]), "sources": x["sources"]} for x in diff["only_b"]],
    }


def _range_diff(field: str, a_res: dict, b_res: Dict[int, dict]) -> dict:
    a_ranges, a_unres = a_res[field]
    if field == "service":
        protos = sorted(set(a_ranges) | {p for r in b_res.values() for p in r[field][0]})
        merged = {"only_a": [], "common": [], "only_b": []}
        for proto in protos:
            d = diff_ranges(a_ranges.get(proto, []), {pid: r[field][0].get(proto, []) for pid, r in b_res.items()})
            part = _with_sources(d, lambda rg, proto=proto: format_port_range(proto, *rg))
            for k in merged:
                merged[k] += part[k]
    else:
        d = diff_ranges(a_ranges, {pid: r[field][0] for pid, r in b_res.items()})
        merged = _with_sources(d, lambda rg: format_ip_range(*rg))
    unres_b = diff_values([], {pid: r[field][1] for pid, r in b_res.items()})["only_b"]
    merged["unresolved_a"] = a_unres
    merged["unresolved_b"] = unres_b
    return merged


def _ref(item: dict) -> dict:
    return {"id": item["id"], "rule_name": item["rule_name"], "seq": item.get("seq"),
            "pending_status": item.get("pending_status")}


# 정책 그리드 필드 → Settings 기본값(policy_builder_defaults) 키
_DEFAULT_KEYS = {
    "from_zone": "from_zone", "source": "source", "user": "source_user", "to_zone": "to_zone",
    "destination": "destination", "service": "service", "application": "application",
}


def _apply_defaults(item: dict, defaults: Optional[dict]) -> dict:
    """대기 신규 정책의 빈 필드를 CLI 생성 때와 같은 기본값으로 채운 사본."""
    if item.get("pending_status") != "new" or not defaults:
        return item
    filled = dict(item)
    for field, key in _DEFAULT_KEYS.items():
        if not (filled.get(field) or "").strip() and (defaults.get(key) or "").strip():
            filled[field] = defaults[key].strip()
    return filled


async def _load_items(db: AsyncSession, device_id: int, ids: List[int], changes) -> Dict[int, dict]:
    """고른 정책만 읽는다(장비 전체를 읽지 않음). changes가 있으면 편집모드 그리드(build_full_order)와
    같은 방식으로 대기 수정을 덧씌우고, 음수 id(-change.id)는 대기 신규 정책으로 만든다."""
    real_ids = [i for i in ids if i > 0]
    items: Dict[int, dict] = {}
    if real_ids:
        stmt = select(Policy).where(Policy.device_id == device_id, Policy.is_active == True, Policy.id.in_(real_ids))  # noqa: E712
        items = {p.id: _policy_to_item(p) for p in (await db.execute(stmt)).scalars().all()}
    for c in sort_modify_changes([c for c in changes if c.change_type == "modify" and c.target_policy_id in items]):
        _apply_modify_overlay(items[c.target_policy_id], c.payload or {})
        items[c.target_policy_id]["pending_status"] = "modified"
    for c in changes:
        if c.change_type == "create" and -c.id in ids:
            items[-c.id] = _create_payload_to_item(c, device_id)
    return items


async def compare_policies(
    db: AsyncSession, device_id: int, a_id: int, b_ids: List[int], defaults: Optional[dict] = None,
    apply_pending: bool = True,
) -> dict:
    """정책 A와 B들(대기 변경 반영 — 음수 id는 대기 신규 정책)을 필드별로 비교한다.
    defaults: Settings의 정책 생성 기본값 — 신규 정책의 빈 필드는 CLI에서 이 값이 되므로 비교도 같게 한다.
    apply_pending: 편집모드면 True(대기 변경 반영), 일반 모드면 False(화면과 같은 동기화 기준 값)."""
    if not b_ids:
        raise ValueError("비교할 정책(B)을 1개 이상 고르세요.")
    if a_id in b_ids:
        raise ValueError("A로 고른 정책이 B에도 들어 있습니다.")
    b_ids = list(dict.fromkeys(b_ids))
    changes = await crud.pending_policy_change.get_by_device(db, device_id) if apply_pending else []
    items = await _load_items(db, device_id, [a_id, *b_ids], changes)
    items = {pid: _apply_defaults(it, defaults) for pid, it in items.items()}
    for pid in [a_id, *b_ids]:
        if pid not in items:
            raise ValueError(f"정책을 찾을 수 없습니다: {pid}")

    addr_map, svc_map, names_by_value = await _load_resolver_maps(db, device_id, changes)
    port_cache: dict = {}
    a_item = items[a_id]
    a_res = _resolve_policy(a_item, addr_map, svc_map, port_cache, names_by_value)
    b_res = {pid: _resolve_policy(items[pid], addr_map, svc_map, port_cache, names_by_value) for pid in b_ids}

    fields = []
    for key, label in FIELDS:
        names = diff_values(split_values(a_item.get(key)), {pid: split_values(items[pid].get(key)) for pid in b_ids})
        ranges = _range_diff(key, a_res, b_res) if key in RANGE_FIELDS else None
        same = not names["only_a"] and not names["only_b"] and (
            ranges is None or (not ranges["only_a"] and not ranges["only_b"]))
        fields.append({"field": key, "label": label, "same": same, "names": names, "ranges": ranges})

    return {"a": _ref(a_item), "b": [_ref(items[pid]) for pid in b_ids], "fields": fields}
