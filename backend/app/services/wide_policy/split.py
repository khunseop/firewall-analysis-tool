"""묶음 하나를 객체 한도에 맞게 분할·축약한다 (분할 먼저, 넓히기는 덩어리별로 필요한 만큼만).

1. 주소를 로그 IP 그대로(이어진 IP는 범위 하나, class_c면 /24 블록을 원 정책 범위로 자른 조각) 두고, 출발지 /24 덩어리를 IP 순서로 탐욕적으로 담아
   최대 분할 수 안에서 객체 한도에 맞으면 그대로 쓴다.
2. 안 맞으면 덩어리(CIDR 블록: /24, auto_widen이면 /23 … /16)를 하나씩 넓힌다. 순서는
   "새로 열리는 IP 수 ÷ 줄어드는 객체 수"가 작은 덩어리부터(빽빽한 곳 먼저)이고, 맞는 가장 적은 넓힘을 고른다.
3. 끝까지 넓혀도 안 맞으면 최대 분할 수로 거의 고르게 나누고 한도 초과를 표시한다.
같은 /24 출발지는 항상 같은 정책에 들어간다. 넓힌 블록은 원 정책 범위로 잘라 로그 IP 없는 조각은 버린다.
"""

import heapq
from bisect import bisect_left, bisect_right
from typing import NamedTuple, Optional

from app.services.wide_policy.ipnum import merge_ranges
from app.services.wide_policy.types import Flow, Limits, PolicyScope

Range = tuple[int, int]
SINGLE_IP = 32
BASE_PREFIX = 24
WIDEN_PREFIXES = list(range(23, 15, -1))

# 노드 상태: (객체 수, 덮는 IP 수, 첫 조각 시작, 마지막 조각 끝). 로그 IP가 없으면 None
_State = Optional[tuple[int, int, int, int]]


class Part(NamedTuple):
    flows: list[Flow]
    sources: list[Range]
    destinations: list[Range]
    prefix: int  # 이 정책에서 가장 넓게 연 블록(넓힘 없으면 32)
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


def _state(pieces: list[Range]) -> _State:
    if not pieces:
        return None
    return len(pieces), sum(b - a + 1 for a, b in pieces), pieces[0][0], pieces[-1][1]


def _join(left: _State, right: _State) -> _State:
    if left is None:
        return right
    if right is None:
        return left
    touch = 1 if left[3] + 1 == right[2] else 0
    return left[0] + right[0] - touch, left[1] + right[1], left[2], right[3]


class _Side:
    """출발지 또는 목적지 한쪽. 블록 트리(/24 → /16)의 현재 상태와 넓혔을 때 조각을 다룬다."""

    def __init__(self, ips: set[int], allowed: list[Range], levels: list[int], class_c: bool = False):
        self.allowed = merge_ranges(allowed)
        self.starts = [a for a, _ in self.allowed]
        self.levels = levels  # 좁은 것부터: [24, 23, ..., 16]
        self.members: dict[tuple[int, int], list[int]] = {}
        for p in levels:
            shift = 32 - p
            for x in ips:
                self.members.setdefault((p, x >> shift), []).append(x)
        for v in self.members.values():
            v.sort()
        # /24 블록을 넓히지 않았을 때: 로그 IP 그대로(이어진 IP는 한 범위). class_c면 /24 통째(원 정책 범위로 자름)
        self._wide: dict[tuple[int, int], list[Range]] = {}
        self.runs: dict[int, list[Range]] = {}
        for (p, k), xs in self.members.items():
            if p == BASE_PREFIX:
                self.runs[k] = (self.widened(p, k) if class_c else
                                [q for r in merge_ranges([(x, x) for x in xs]) for q in self._clip(r)])
        self.cur: dict[tuple[int, int], _State] = {}
        for k, pieces in self.runs.items():
            self.cur[(BASE_PREFIX, k)] = _state(pieces)
        for p in levels[1:]:
            for (q, k) in self.members:
                if q == p:
                    self.cur[(p, k)] = self._children(p, k)

    def _clip(self, r: Range) -> list[Range]:
        out = []
        i = max(bisect_right(self.starts, r[0]) - 1, 0)
        while i < len(self.allowed) and self.allowed[i][0] <= r[1]:
            lo, hi = max(r[0], self.allowed[i][0]), min(r[1], self.allowed[i][1])
            if lo <= hi:
                out.append((lo, hi))
            i += 1
        return out

    def _children(self, p: int, k: int) -> _State:
        return _join(self.cur.get((p + 1, 2 * k)), self.cur.get((p + 1, 2 * k + 1)))

    def widened(self, p: int, k: int) -> list[Range]:
        """블록 (p, k)를 통째로 열었을 때 조각: 원 정책 범위로 자르고 로그 IP 없는 조각은 버린다."""
        key = (p, k)
        if key not in self._wide:
            shift = 32 - p
            xs = self.members[key]
            pieces = []
            for a, b in self._clip((k << shift, ((k + 1) << shift) - 1)):
                i = bisect_left(xs, a)
                if i < len(xs) and xs[i] <= b:
                    pieces.append((a, b))
            self._wide[key] = pieces
        return self._wide[key]

    def apply(self, p: int, k: int) -> list[tuple[int, int]]:
        """블록을 넓히고 상태가 바뀐 상위 블록들을 돌려준다."""
        self.cur[(p, k)] = _state(self.widened(p, k))
        changed = []
        for q in range(p - 1, self.levels[-1] - 1, -1):
            k >>= 1
            self.cur[(q, k)] = self._children(q, k)
            changed.append((q, k))
        return changed


def _widen_order(sides: list[_Side]) -> list[tuple[int, int, int]]:
    """(쪽, prefix, key)를 넓힐 순서대로. 열리는 IP 수 ÷ 줄어드는 객체 수가 작은 것부터, 같으면 좁은 블록부터."""
    heap: list = []

    def push(si: int, p: int, k: int) -> None:
        cur = sides[si].cur[(p, k)]
        after = _state(sides[si].widened(p, k))
        saved = cur[0] - after[0]
        if saved > 0:
            heapq.heappush(heap, ((after[1] - cur[1]) / saved, -p, si, k, p, cur))

    for si, side in enumerate(sides):
        for (p, k) in side.cur:
            push(si, p, k)
    applied: list[set] = [set() for _ in sides]
    ops = []
    while heap:
        _, _, si, k, p, snap = heapq.heappop(heap)
        side = sides[si]
        if (p, k) in applied[si] or side.cur[(p, k)] != snap:
            continue  # 이미 넓혔거나 상태가 바뀐 낡은 항목
        if any((q, k >> (p - q)) in applied[si] for q in range(p - 1, side.levels[-1] - 1, -1)):
            continue  # 상위 블록을 이미 넓힘
        applied[si].add((p, k))
        ops.append((si, p, k))
        for q, kk in side.apply(p, k):
            push(si, q, kk)
    return ops


class _Cover:
    """넓힘 m개를 적용했을 때 IP가 속한 조각과 그 블록 prefix."""

    def __init__(self, side: _Side, ips: set[int], ops: list[tuple[int, int, int]], si: int, class_c: bool):
        self.side = side
        self.class_c = class_c
        order = {(p, k): i for i, (s, p, k) in enumerate(ops) if s == si}
        widest_first = sorted(side.levels)
        self.chain: dict[int, list[tuple[int, int, int]]] = {}
        for x in ips:
            self.chain[x] = [(order[(p, x >> (32 - p))], p, x >> (32 - p))
                             for p in widest_first if (p, x >> (32 - p)) in order]

    def piece(self, x: int, m: int) -> tuple[Range, int]:
        for i, p, k in self.chain[x]:
            if i < m:
                return _find(self.side.widened(p, k), x), p
        r = _find(self.side.runs[x >> 8], x)
        return r, (BASE_PREFIX if self.class_c and r != (x, x) else SINGLE_IP)


def _find(pieces: list[Range], x: int) -> Range:
    i = bisect_right(pieces, (x, 2**64)) - 1
    return pieces[i]


class _MergedCount:
    """서로 겹치지 않는 조각을 더해 가며 병합 후 개수를 센다(맞닿은 조각은 하나)."""

    def __init__(self):
        self.seen: set[Range] = set()
        self.starts: set[int] = set()
        self.ends: set[int] = set()
        self.total = 0

    def add(self, pieces: set[Range]) -> None:
        for a, b in pieces:
            if (a, b) in self.seen:
                continue
            self.seen.add((a, b))
            self.total += 1 - (a - 1 in self.ends) - (b + 1 in self.starts)
            self.starts.add(a)
            self.ends.add(b)


def _unit_pieces(units: list[_Unit], src: _Cover, dst: _Cover, m: int):
    out = []
    for u in units:
        s = [src.piece(x, m) for x in u.srcs]
        d = [dst.piece(x, m) for x in u.dsts]
        out.append(({r for r, _ in s}, {r for r, _ in d}, min([p for _, p in s + d], default=SINGLE_IP)))
    return out


def _pack(pieces, limits: Limits) -> Optional[list[list[int]]]:
    out: list[list[int]] = []
    cur: list[int] = []
    src, dst = _MergedCount(), _MergedCount()
    for i, (sp, dp, _) in enumerate(pieces):
        src.add(sp)
        dst.add(dp)
        if src.total + dst.total <= limits.max_objects:
            cur.append(i)
            continue
        if not cur:
            return None  # 덩어리 하나가 혼자 초과
        out.append(cur)
        if len(out) >= limits.max_split:
            return None
        cur = [i]
        src, dst = _MergedCount(), _MergedCount()
        src.add(sp)
        dst.add(dp)
        if src.total + dst.total > limits.max_objects:
            return None
    out.append(cur)
    return out


def _even_chunks(n: int, k: int) -> list[list[int]]:
    q, r = divmod(n, k)
    out, i = [], 0
    for c in range(k):
        size = q + (1 if c < r else 0)
        out.append(list(range(i, i + size)))
        i += size
    return out


def _make_part(units: list[_Unit], pieces, idx: list[int], max_objects: int) -> Part:
    sources = merge_ranges([r for i in idx for r in pieces[i][0]])
    destinations = merge_ranges([r for i in idx for r in pieces[i][1]])
    return Part(
        [f for i in idx for f in units[i].flows],
        sources,
        destinations,
        min(pieces[i][2] for i in idx),
        len(sources) + len(destinations) > max_objects,
    )


def plan_bucket(flows: list[Flow], scope: PolicyScope, limits: Limits) -> list[Part]:
    units = _units(flows)
    if not units:
        return []
    levels = [BASE_PREFIX] + (WIDEN_PREFIXES if limits.auto_widen else [])
    srcs = set().union(*(u.srcs for u in units))
    dsts = set().union(*(u.dsts for u in units))
    sides = [_Side(srcs, scope.src, levels, limits.class_c), _Side(dsts, scope.dst, levels, limits.class_c)]
    ops = _widen_order(sides)
    src, dst = (_Cover(sides[0], srcs, ops, 0, limits.class_c),
                _Cover(sides[1], dsts, ops, 1, limits.class_c))

    def attempt(m: int):
        pieces = _unit_pieces(units, src, dst, m)
        return pieces, _pack(pieces, limits)

    pieces, groups = attempt(0)
    if groups is None:
        pieces, groups = attempt(len(ops))
        if groups is None:
            chunks = _even_chunks(len(units), min(limits.max_split, len(units)))
            return [_make_part(units, pieces, c, limits.max_objects) for c in chunks]
        lo, hi = 0, len(ops)  # attempt(lo) 실패, attempt(hi) 성공 — 맞는 가장 적은 넓힘을 찾는다
        best = (pieces, groups)
        while hi - lo > 1:
            mid = (lo + hi) // 2
            p, g = attempt(mid)
            if g is None:
                lo = mid
            else:
                hi, best = mid, (p, g)
        pieces, groups = best
    return [_make_part(units, pieces, g, limits.max_objects) for g in groups]
