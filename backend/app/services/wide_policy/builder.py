"""통신 묶음별 분석(대체) 정책 후보 생성.

입력 통신은 이미 원 정책 범위 안이라고 가정한다(파이프라인이 out_of_scope_reason으로 걸러 냄).
주소·포트는 항상 원 정책 범위로 잘라 내므로 후보가 원 정책보다 넓어지지 않는다.
"""

import re
from collections import Counter

from app.services.wide_policy.aggregate import port_ranges
from app.services.wide_policy.grouping import (
    OTHER_APPS,
    OTHER_SERVICES,
    WELL_KNOWN_MAX,
    code_of,
    is_icmp_group,
    make_classifier,
)
from app.services.wide_policy.ipnum import range_to_literal
from app.services.wide_policy.split import plan_bucket
from app.services.wide_policy.types import Candidate, Flow, Limits, PolicyScope

_TAIL_GROUPS = [OTHER_APPS, OTHER_SERVICES]
MAX_NAME_LEN = 63  # PAN-OS 보안 정책명 최대 길이


def group_key(group: str, from_zone: str, to_zone: str) -> str:
    return f"{group}|{from_zone}|{to_zone}"


def _zone(flow_zone: str, scope_zones, vendor: str, policy_zone: str = "") -> str:
    if (vendor or "").lower() == "ngf":
        # NGF는 로그 존을 받지 않고 기준정책 존(동기화 때 멤버 존에서 채움)을 그대로 쓴다
        return policy_zone
    if flow_zone:
        return flow_zone
    if scope_zones is not None:
        return ",".join(sorted(scope_zones))
    return "any"


_NAME_BAD_CHARS = re.compile(r"[^A-Za-z0-9_.-]")


def sanitize_rule_name(name: str) -> str:
    """기준정책명을 정책명에 쓸 수 있게 정리: 공백은 _, 허용 문자 밖은 -."""
    return _NAME_BAD_CHARS.sub("-", name.replace(" ", "_"))


def policy_base_name(rule_name: str, code: str, reserve: int = 0) -> str:
    """`<룰>_Analysis_<코드>`. 이름이 길면 룰 부분만 잘라 코드와 뒤 접미사(reserve자)가 남게 한다."""
    tail = f"_Analysis_{code}"
    room = max(MAX_NAME_LEN - len(tail) - reserve, 1)
    return f"{sanitize_rule_name(rule_name)[:room]}{tail}"


def _proto_order(proto: str) -> tuple[int, str]:
    return ({"tcp": 0, "udp": 1}.get(proto, 2), proto)


def _port_literal(proto: str, lo: int, hi: int) -> str:
    return f"{proto}/{lo}" if lo == hi else f"{proto}/{lo}-{hi}"


def _services(group: str, flows: list[Flow], scope: PolicyScope, max_services: int) -> tuple[list[str], bool]:
    """서비스 리터럴과 넓힘 여부. 한도를 넘으면 프로토콜별 최솟값~최댓값 범위로,
    그래도 넘으면 원 정책 서비스 칸의 이름 그대로(더 적을 때만) 연다."""
    if scope.app_default:
        return ["application-default"], False
    by_proto: dict[str, set[int]] = {}
    for f in flows:
        by_proto.setdefault(f.protocol, set()).add(f.dst_port)
    protos = sorted(by_proto, key=_proto_order)
    out = _exact_services(group, by_proto, protos, scope)
    if len(out) <= max_services:
        return out, False
    ranged = [
        _port_literal(proto, lo, hi)
        for proto in protos
        for lo, hi in port_ranges(by_proto[proto], [] if scope.service_any else scope.services[proto], as_range=True)
    ]
    if len(ranged) <= max_services:
        return ranged, True
    # 원 정책 서비스 이름(서비스 그룹 등) 그대로가 더 적으면 통째로 연다
    base = list(scope.service_tokens)
    return (base if base and len(base) < len(ranged) else ranged), True


def _exact_services(group: str, by_proto: dict[str, set[int]], protos: list[str], scope: PolicyScope) -> list[str]:
    out = []
    for proto in protos:
        allowed = [] if scope.service_any else scope.services[proto]
        ports = by_proto[proto]
        if group == OTHER_SERVICES:
            # 1024 이하는 찍힌 포트만, 넘는 포트는 최솟값~최댓값 범위로
            ranges = (port_ranges({p for p in ports if p <= WELL_KNOWN_MAX}, allowed, as_range=False)
                      + port_ranges({p for p in ports if p > WELL_KNOWN_MAX}, allowed, as_range=True))
        else:
            ranges = port_ranges(ports, allowed, as_range=False)
        out.extend(_port_literal(proto, lo, hi) for lo, hi in ranges)
    return out


def build_candidates(
    flows: list[Flow],
    scope: PolicyScope,
    groups: list[dict],
    limits: Limits,
    vendor: str = "paloalto",
) -> list[Candidate]:
    classify = make_classifier(groups, scope.app_default)
    buckets: dict[tuple[str, str, str], list[Flow]] = {}
    for f in flows:
        # R7: 서비스 any가 아닌데 해당 프로토콜 허용 범위가 없으면 범위 밖 통신 — verify가 누락으로 알린다
        if not scope.app_default and not scope.service_any and not scope.services.get(f.protocol):
            continue
        key = (
            classify(f),
            _zone(f.src_zone, scope.from_zones, vendor, scope.from_zone),
            _zone(f.dst_zone, scope.to_zones, vendor, scope.to_zone),
        )
        buckets.setdefault(key, []).append(f)

    icmp_names = {g["name"] for g in groups if is_icmp_group(g)}
    order = {name: i for i, name in enumerate([g["name"] for g in groups] + _TAIL_GROUPS)}
    keys = sorted(buckets, key=lambda k: (order.get(k[0], len(order)), k[1], k[2]))

    candidates = []
    for group, fz, tz in keys:
        parts = plan_bucket(buckets[(group, fz, tz)], scope, limits)
        # 분할 접미사(_i)와 이름 충돌 시 붙는 _n(3자)을 위한 자리를 남긴다
        reserve = 3 + (len(f"_{len(parts)}") if len(parts) > 1 else 0)
        base = policy_base_name(scope.rule_name, code_of(group, groups), reserve)
        for i, part in enumerate(parts, 1):
            suffix = f"_{i}" if len(parts) > 1 else ""
            members = part.flows
            if group in icmp_names:
                # 팔로알토는 ICMP 서비스 객체가 없으므로 앱(ping/icmp) + application-default, NGF는 ICMP 서비스
                services_widened = False
                if (vendor or "").lower() == "ngf":
                    services = ["icmp"]
                    apps = ["any"] if scope.applications is None else sorted({f.application for f in members})
                else:
                    services, apps = ["application-default"], sorted({f.application for f in members})
            else:
                services, services_widened = _services(group, members, scope, limits.max_services)
                if scope.applications is None:
                    apps = ["any"]
                else:
                    apps = sorted({f.application for f in members if f.application})
            candidates.append(Candidate(
                name=base[:MAX_NAME_LEN - len(suffix)] + suffix,
                group=group,
                from_zone=fz,
                to_zone=tz,
                sources=[range_to_literal(a, b) for a, b in part.sources],
                destinations=[range_to_literal(a, b) for a, b in part.destinations],
                services=services,
                services_widened=services_widened,
                applications=apps,
                flow_count=len(members),
                src_before=len({f.src_ip for f in members}),
                dst_before=len({f.dst_ip for f in members}),
                widened=part.prefix < 24,
                base_policy=scope.rule_name,
                prefix=part.prefix,
                part=i,
                parts=len(parts),
                over_limit=part.over_limit,
            ))

    counts = Counter(c.name for c in candidates)
    used = {name for name, n in counts.items() if n == 1}
    seen: Counter = Counter()
    for c in candidates:
        if counts[c.name] > 1:
            base = c.name
            while True:
                seen[base] += 1
                suffix = f"_{seen[base]}"
                name = base[:MAX_NAME_LEN - len(suffix)] + suffix
                if name not in used:
                    break
            used.add(name)
            c.name = name
    return candidates
