"""정책 비교 — 정책 A와 정책 B(1개 이상)를 필드별로 맞대 A에만 / 공통 / B에만으로 나눈다.

판정(좋다/나쁘다)은 하지 않고 차이만 계산한다. B가 여러 개면 B 전체를 합친 것과 A를 비교하며,
각 차이가 B 중 어느 정책에서 왔는지(sources)를 함께 돌려준다.
"""
import ipaddress
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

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
        srcs = tuple(sorted(pid for pid, d in b_depth.items() if d > 0))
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
