"""증분 분석: 이전에 만들어 장비에 반영한 분석정책(기존 생성정책)을 감안해 추가 로그를 나눈다.

입력 통신은 이미 원 광대역 정책 범위 안이라고 가정한다(파이프라인이 먼저 걸러 냄).
1. 기존 생성정책 중 하나가 이미 허용하는 통신 → covered(제외)
2. 출발지만 빼면 기존 생성정책에 맞는 통신(서비스·목적지·존·앱이 같음) → 그 정책에 출발지 추가 수정안
3. 나머지 → rest(신규 정책 후보로 묶음)
여러 기존 정책이 맞으면 목록 순서상 첫 정책을 고친다.
"""

from collections import Counter
from dataclasses import dataclass, field, replace

from app.services.wide_policy.builder import MAX_NAME_LEN
from app.services.wide_policy.ipnum import clip, merge_ranges, range_to_literal
from app.services.wide_policy.scope import out_of_scope_reason
from app.services.wide_policy.split import _Objects
from app.services.wide_policy.types import Candidate, Flow, Limits, PolicyScope

Range = tuple[int, int]
_ANY_SRC = [(0, 2**32 - 1)]


@dataclass
class Increment:
    covered: list[Flow] = field(default_factory=list)
    modifications: list[dict] = field(default_factory=list)
    rest: list[Flow] = field(default_factory=list)


def _subtract(ranges: list[Range], minus: list[Range]) -> list[Range]:
    """정렬·병합된 ranges에서 minus 구간을 뺀다."""
    out = []
    for a, b in ranges:
        cur = a
        for s, e in minus:
            if e < cur or s > b:
                continue
            if s > cur:
                out.append((cur, s - 1))
            cur = max(cur, e + 1)
            if cur > b:
                break
        if cur <= b:
            out.append((cur, b))
    return out


def _add_sources(flows: list[Flow], orig: PolicyScope, existing: PolicyScope, class_c: bool) -> list[str]:
    """추가할 출발지 객체: 로그 IP(class_c면 /24)를 원 정책 범위로 자르고 기존 정책 출발지는 뺀다."""
    pieces: list[Range] = []
    for ip in {f.src_ip for f in flows}:
        block = ((ip >> 8) << 8, ((ip >> 8) << 8) + 255) if class_c else (ip, ip)
        pieces.extend(clip(block, orig.src))
    ranges = _subtract(merge_ranges(pieces), merge_ranges(existing.src))
    return [range_to_literal(a, b) for a, b in _Objects(orig.src).of(ranges)]


def plan_increment(flows: list[Flow], orig: PolicyScope, existing: list[PolicyScope], limits: Limits) -> Increment:
    inc = Increment()
    loose = [replace(s, src=_ANY_SRC) for s in existing]  # 출발지 조건만 푼 기존 정책
    to_modify: dict[int, list[Flow]] = {}
    for f in flows:
        if any(out_of_scope_reason(f, s) is None for s in existing):
            inc.covered.append(f)
            continue
        i = next((i for i, s in enumerate(loose) if out_of_scope_reason(f, s) is None), None)
        if i is None:
            inc.rest.append(f)
        else:
            to_modify.setdefault(i, []).append(f)
    for i in sorted(to_modify):
        members = to_modify[i]
        inc.modifications.append({
            "policy": existing[i].rule_name,
            "add_sources": _add_sources(members, orig, existing[i], limits.class_c),
            "flow_count": len(members),
            "src_count": len({f.src_ip for f in members}),
        })
    return inc


def avoid_names(candidates: list[Candidate], taken: set[str]) -> None:
    """신규 정책명이 기존 정책명과 겹치면 `_n`을 붙여 피한다(제자리 수정)."""
    used = set(taken) | {c.name for c in candidates if c.name not in taken}
    seen: Counter = Counter()
    for c in candidates:
        if c.name not in taken:
            continue
        base = c.name
        while True:
            seen[base] += 1
            suffix = f"_{seen[base]}"
            name = base[:MAX_NAME_LEN - len(suffix)] + suffix
            if name not in used:
                break
        used.add(name)
        c.name = name
