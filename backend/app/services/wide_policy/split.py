"""묶음 하나를 객체 한도에 맞게 축약·분할한다 (spec §9.1).

단계: 단일 IP(prefix 32) → /24 → (auto_widen이면) /23 … /16. 단계마다 출발지 /24 덩어리를 IP 순서로
탐욕적으로 담아 필요한 정책 수(최대 max_split)를 구하고, 정책 수가 가장 적은 단계를 고른다(같으면 좁은 단계).
끝까지 안 맞으면 마지막 단계 결과를 max_split개로 거의 고르게 나누고 한도 초과를 표시한다.
같은 /24 출발지는 항상 같은 정책에 들어가고, 각 정책의 주소는 그 정책 통신에서만 만든다.
"""

from bisect import bisect_right
from typing import NamedTuple, Optional

from app.services.wide_policy.aggregate import Range, aggregate
from app.services.wide_policy.ipnum import clip, merge_ranges
from app.services.wide_policy.types import Flow, Limits, PolicyScope

SINGLE_IP = 32
WIDEN_PREFIXES = list(range(23, 15, -1))


class Part(NamedTuple):
    flows: list[Flow]
    sources: list[Range]
    destinations: list[Range]
    prefix: int
    over_limit: bool


class _Unit(NamedTuple):
    flows: list[Flow]
    srcs: set[int]
    dsts: set[int]


def _units(flows: list[Flow]) -> list[_Unit]:
    by_key: dict[int, list[Flow]] = {}
    for f in flows:
        by_key.setdefault(f.src_ip >> 8, []).append(f)
    return [
        _Unit(by_key[k], {f.src_ip for f in by_key[k]}, {f.dst_ip for f in by_key[k]})
        for k in sorted(by_key)
    ]


class _SideCount:
    """IP를 더해 가며 len(aggregate(ips, allowed, prefix))를 유지한다.

    aggregate는 블록마다 독립적으로 조각을 만들고 병합하므로, 개수 = Σ(블록 안 병합 조각 수)
    − (이웃 블록 사이 맞닿은 곳 수)다. IP가 새로 들어온 블록만 다시 계산한다.
    """

    def __init__(self, allowed: list[Range], prefix: int):
        self.allowed = allowed
        # 정렬·병합된 목록이면 bisect로 겹치는 구간만 본다(실제 정책 범위는 항상 병합돼 있음)
        self.fast = allowed == merge_ranges(allowed)
        self.starts = [a for a, _ in allowed]
        self.shift = 32 - prefix
        self.members: dict[int, set[int]] = {}
        self.local: dict[int, tuple[int, int, int]] = {}  # key → (조각 수, 첫 시작, 끝)
        self.total = 0

    def _clip(self, r: Range) -> list[Range]:
        if not self.fast:
            return clip(r, self.allowed)
        out = []
        i = max(bisect_right(self.starts, r[0]) - 1, 0)
        while i < len(self.allowed) and self.allowed[i][0] <= r[1]:
            lo, hi = max(r[0], self.allowed[i][0]), min(r[1], self.allowed[i][1])
            if lo <= hi:
                out.append((lo, hi))
            i += 1
        return out

    def _block(self, key: int) -> tuple[int, int, int]:
        members = self.members[key]
        if len(members) == 1:
            x = next(iter(members))
            r = (x, x)
        else:
            r = (key << self.shift, ((key + 1) << self.shift) - 1)
        kept = [p for p in self._clip(r) if any(p[0] <= x <= p[1] for x in members)]
        merged = merge_ranges(kept)
        return (len(merged), merged[0][0], merged[-1][1]) if merged else (0, 0, 0)

    def _joined(self, k: int) -> int:
        a, b = self.local.get(k), self.local.get(k + 1)
        return int(bool(a and b and a[0] and b[0] and a[2] + 1 == b[1]))

    def add(self, ips: set[int]) -> None:
        touched = set()
        for x in ips:
            k = x >> self.shift
            m = self.members.setdefault(k, set())
            if x not in m:
                m.add(x)
                touched.add(k)
        if not touched:
            return
        pairs = {j for k in touched for j in (k - 1, k)}
        self.total += sum(self._joined(j) for j in pairs)
        self.total -= sum(self.local[k][0] for k in touched if k in self.local)
        for k in touched:
            self.local[k] = self._block(k)
        self.total += sum(self.local[k][0] for k in touched)
        self.total -= sum(self._joined(j) for j in pairs)


class _Counter:
    def __init__(self, scope: PolicyScope, prefix: int):
        self.src = _SideCount(scope.src, prefix)
        self.dst = _SideCount(scope.dst, prefix)

    def add(self, u: _Unit) -> int:
        self.src.add(u.srcs)
        self.dst.add(u.dsts)
        return self.src.total + self.dst.total


def _make_part(units: list[_Unit], scope: PolicyScope, prefix: int, max_objects: int) -> Part:
    flows = [f for u in units for f in u.flows]
    sources = aggregate(set().union(*(u.srcs for u in units)), scope.src, prefix)
    destinations = aggregate(set().union(*(u.dsts for u in units)), scope.dst, prefix)
    return Part(flows, sources, destinations, prefix, len(sources) + len(destinations) > max_objects)


def _greedy(units: list[_Unit], scope: PolicyScope, limits: Limits, prefix: int) -> Optional[list[list[_Unit]]]:
    out: list[list[_Unit]] = []
    cur: list[_Unit] = []
    counter = _Counter(scope, prefix)
    for u in units:
        if counter.add(u) <= limits.max_objects:
            cur.append(u)
            continue
        if not cur:
            return None  # 덩어리 하나가 혼자 초과
        out.append(cur)
        if len(out) >= limits.max_split:
            return None
        cur = [u]
        counter = _Counter(scope, prefix)
        if counter.add(u) > limits.max_objects:
            return None
    out.append(cur)
    return out


def _even_chunks(units: list[_Unit], k: int) -> list[list[_Unit]]:
    q, r = divmod(len(units), k)
    out, i = [], 0
    for n in range(k):
        size = q + (1 if n < r else 0)
        out.append(units[i:i + size])
        i += size
    return out


def plan_bucket(flows: list[Flow], scope: PolicyScope, limits: Limits) -> list[Part]:
    units = _units(flows)
    if not units:
        return []
    levels = [SINGLE_IP, 24] + (WIDEN_PREFIXES if limits.auto_widen else [])
    # 정책 수가 가장 적은 단계를 고르고, 같으면 더 좁은(앞) 단계를 쓴다. 1개로 맞으면 더 볼 필요 없다.
    best: Optional[tuple[int, list[list[_Unit]]]] = None
    for prefix in levels:
        groups = _greedy(units, scope, limits, prefix)
        if groups is not None and (best is None or len(groups) < len(best[1])):
            best = (prefix, groups)
            if len(groups) == 1:
                break
    if best is not None:
        prefix, groups = best
        return [_make_part(g, scope, prefix, limits.max_objects) for g in groups]
    last = levels[-1]
    chunks = _even_chunks(units, min(limits.max_split, len(units)))
    return [_make_part(c, scope, last, limits.max_objects) for c in chunks]
