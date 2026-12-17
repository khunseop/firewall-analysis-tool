"""후보 정책 검증: 누락(어느 후보에도 걸리지 않는 통신)과 과허용(원 정책보다 넓은 후보)."""

import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from typing import Optional

from app.services.wide_policy.grouping import ICMP_APPS
from app.services.wide_policy.ipnum import literal_to_ranges, merge_ranges
from app.services.wide_policy.types import Candidate, Flow, PolicyScope, VerifyResult

Range = tuple[int, int]
_SERVICE_RE = re.compile(r"^([a-z0-9]+)/(\d+)(?:-(\d+))?$")
_APP_DEFAULT = "application-default"
_ICMP = "icmp"


def _icmp_allowed(scope: PolicyScope) -> bool:
    return scope.service_any or bool(scope.services.get(_ICMP))


def _within(ranges: list[Range], r: Range) -> bool:
    """r 전체가 정렬·병합된 ranges 중 한 구간 안에 있는가."""
    i = bisect_right(ranges, (r[0], 2**64)) - 1
    return i >= 0 and ranges[i][0] <= r[0] and r[1] <= ranges[i][1]


def _contains(ranges: list[Range], n: int) -> bool:
    return _within(ranges, (n, n))


def _parse_service(lit: str) -> Optional[tuple[str, Range]]:
    m = _SERVICE_RE.match(lit.strip().lower())
    if not m:
        return None
    lo = int(m.group(2))
    hi = int(m.group(3)) if m.group(3) else lo
    if not 0 <= lo <= hi <= 65535:
        return None
    return m.group(1), (lo, hi)


def _zone_values(z: str) -> list[str]:
    return [t.strip() for t in z.split(",")]


def _zone_is_any(values: list[str]) -> bool:
    return any(v.lower() in ("any", "") for v in values)


@dataclass
class _Compiled:
    name: str
    src: list[Range]
    dst: list[Range]
    ports: dict[str, list[Range]]
    ports_any: bool
    app_default: bool
    from_any: bool
    from_zones: set[str]
    to_any: bool
    to_zones: set[str]
    apps_any: bool
    apps: set[str]


def _addr_ranges(literals: list[str]) -> list[Range]:
    out: list[Range] = []
    for lit in literals:
        try:
            out.extend(literal_to_ranges(lit))
        except ValueError:
            continue
    return merge_ranges(out)


def _compile(c: Candidate, scope: PolicyScope) -> _Compiled:
    ports: dict[str, list[Range]] = {}
    ports_any = False
    base_tokens = set(scope.service_tokens)
    for lit in c.services:
        if lit in base_tokens:  # 원 정책 서비스 이름 그대로 → 원 정책 서비스 범위 전체
            ports_any = ports_any or scope.service_any
            for proto, rs in scope.services.items():
                ports.setdefault(proto, []).extend(rs)
            continue
        if lit.strip().lower() == _ICMP:  # NGF ICMP 서비스(포트 없음)
            ports.setdefault(_ICMP, []).append((0, 65535))
            continue
        parsed = _parse_service(lit)
        if parsed:
            ports.setdefault(parsed[0], []).append(parsed[1])
    fz, tz = _zone_values(c.from_zone), _zone_values(c.to_zone)
    apps = {a.strip().lower() for a in c.applications}
    return _Compiled(
        name=c.name,
        src=_addr_ranges(c.sources),
        dst=_addr_ranges(c.destinations),
        ports={p: merge_ranges(r) for p, r in ports.items()},
        ports_any=ports_any,
        app_default=any(s.strip().lower() == _APP_DEFAULT for s in c.services),
        from_any=_zone_is_any(fz),
        from_zones=set(fz),
        to_any=_zone_is_any(tz),
        to_zones=set(tz),
        apps_any="any" in apps,
        apps=apps,
    )


def _matches(c: _Compiled, f: Flow) -> bool:
    if not (_contains(c.src, f.src_ip) and _contains(c.dst, f.dst_ip)):
        return False
    app = f.application.lower()
    app_ok = c.apps_any or app in c.apps
    svc_ok = c.ports_any or (c.app_default and app_ok) or _contains(c.ports.get(f.protocol.lower(), []), f.dst_port)
    if not (svc_ok and app_ok):
        return False
    if f.src_zone and not c.from_any and f.src_zone not in c.from_zones:
        return False
    if f.dst_zone and not c.to_any and f.dst_zone not in c.to_zones:
        return False
    return True


def _over_reasons(c: Candidate, scope: PolicyScope) -> list[str]:
    reasons = []
    for label, literals, allowed in (("출발지", c.sources, scope.src), ("목적지", c.destinations, scope.dst)):
        if not literals:
            reasons.append(f"{label}이(가) 비어 있음")
        merged = merge_ranges(allowed)
        for lit in literals:
            try:
                ranges = literal_to_ranges(lit)
            except ValueError:
                reasons.append(f"{label} {lit} 을(를) 해석할 수 없음")
                continue
            if not all(_within(merged, r) for r in ranges):
                reasons.append(f"{label} {lit} 이(가) 원 정책 범위 밖")

    if not c.services:
        reasons.append("서비스가 비어 있음")
    for lit in c.services:
        if lit in scope.service_tokens:
            continue  # 원 정책 서비스 그대로라 넓어지지 않는다
        if lit.strip().lower() == _APP_DEFAULT:
            # 원 정책이 application-default가 아니어도, ICMP 앱(ping/icmp)만 여는 정책은 원 정책이 ICMP를 허용하면 범위 안
            icmp_only = bool(c.applications) and all(a.strip().lower() in ICMP_APPS for a in c.applications)
            if not (scope.app_default or (icmp_only and _icmp_allowed(scope))):
                reasons.append(f"서비스 {lit} 이(가) 원 정책 범위 밖")
            continue
        if lit.strip().lower() == _ICMP:
            if not _icmp_allowed(scope):
                reasons.append(f"서비스 {lit} 이(가) 원 정책 범위 밖")
            continue
        parsed = _parse_service(lit)
        if parsed is None:
            reasons.append(f"서비스 {lit} 을(를) 해석할 수 없음")
            continue
        proto, r = parsed
        if not scope.service_any and not _within(merge_ranges(scope.services.get(proto, [])), r):
            reasons.append(f"서비스 {lit} 이(가) 원 정책 범위 밖")

    for label, zone, allowed in (("출발지", c.from_zone, scope.from_zones), ("목적지", c.to_zone, scope.to_zones)):
        if allowed is None:
            continue
        for v in _zone_values(zone):
            if v not in allowed:
                reasons.append(f"{label} 존 {v or '(빈 값)'} 이(가) 원 정책 범위 밖")

    if scope.applications is not None:
        allowed_apps = {a.lower() for a in scope.applications}
        if not c.applications:
            reasons.append("애플리케이션이 비어 있음")
        for a in c.applications:
            if a.strip().lower() in ("any", "") or a.strip().lower() not in allowed_apps:
                reasons.append(f"애플리케이션 {a or '(빈 값)'} 이(가) 원 정책 범위 밖")
    return reasons


def verify(candidates: list[Candidate], flows: list[Flow], scope: PolicyScope) -> VerifyResult:
    compiled = [_compile(c, scope) for c in candidates]
    missing: list[Flow] = []
    assignments: list[str] = []
    for f in flows:
        hit = next((c.name for c in compiled if _matches(c, f)), "")
        assignments.append(hit)
        if not hit:
            missing.append(f)
    over = [(c.name, r) for c in candidates for r in _over_reasons(c, scope)]
    over.extend((name, "정책명 중복") for name, n in Counter(c.name for c in candidates).items() if n > 1)
    return VerifyResult(missing=missing, over=over, assignments=assignments)
