"""주소·포트 축약.

A(기본): 로그 IP를 /24 블록으로 묶는다. B(선택): 목표 객체 수에 닿을 때까지 /23→/16으로 넓힌다.
결과는 항상 원 정책 허용 범위(allowed) 안에 있고, 로그 IP/포트를 하나도 빠뜨리지 않으며,
로그가 하나도 없는 조각은 남기지 않는다.
"""

from bisect import bisect_left
from typing import Optional

from app.services.wide_policy.ipnum import clip, merge_ranges

Range = tuple[int, int]


def _has_point(sorted_pts: list[int], r: Range) -> bool:
    i = bisect_left(sorted_pts, r[0])
    return i < len(sorted_pts) and sorted_pts[i] <= r[1]


def _keep_logged(pieces: list[Range], sorted_pts: list[int]) -> list[Range]:
    return [p for p in pieces if _has_point(sorted_pts, p)]


def aggregate(ips: set[int], allowed: list[Range], prefix: int) -> list[Range]:
    """IP마다 prefix 블록을 만들어 allowed로 자르고, 로그 IP 없는 조각은 버린 뒤 병합한다.

    블록 안 로그 IP가 하나뿐이면 그 IP 단일 범위로 둔다.
    """
    shift = 32 - prefix
    blocks: dict[int, list[int]] = {}
    for x in ips:
        blocks.setdefault(x >> shift, []).append(x)
    pieces: list[Range] = []
    for key, members in blocks.items():
        if len(members) == 1:
            r = (members[0], members[0])
        else:
            r = (key << shift, ((key + 1) << shift) - 1)
        pieces.extend(_keep_logged(clip(r, allowed), sorted(members)))
    return merge_ranges(pieces)


def widen(
    src_ips: set[int],
    dst_ips: set[int],
    src_allowed: list[Range],
    dst_allowed: list[Range],
    target: Optional[int],
) -> tuple[list[Range], list[Range]]:
    """/24 결과에서 시작해 /23→/16으로 넓힌다. 매 단계 객체가 많은 쪽부터.

    target이 있으면 출발지+목적지 객체 수가 target 이하가 되는 즉시 멈추고,
    끝내 못 미치면 /16 결과를 돌려준다. target이 없으면 /16까지 넓힌다.
    """
    sides = {
        "src": (src_ips, src_allowed),
        "dst": (dst_ips, dst_allowed),
    }
    result = {name: aggregate(ips, allowed, 24) for name, (ips, allowed) in sides.items()}

    def met() -> bool:
        return target is not None and len(result["src"]) + len(result["dst"]) <= target

    if met():
        return result["src"], result["dst"]
    for prefix in range(23, 15, -1):
        order = ["src", "dst"] if len(result["src"]) >= len(result["dst"]) else ["dst", "src"]
        for name in order:
            ips, allowed = sides[name]
            result[name] = aggregate(ips, allowed, prefix)
            if met():
                return result["src"], result["dst"]
    return result["src"], result["dst"]


def port_ranges(ports: set[int], allowed: list[Range], as_range: bool) -> list[Range]:
    """as_range=False면 포트별 단일 범위, True면 (min, max)를 allowed로 자르고 포트 없는 조각을 버린다.

    allowed가 빈 목록이면 서비스 any(제한 없음)로 본다.
    """
    if not ports:
        return []
    pts = sorted(ports)
    if not as_range:
        singles = [(p, p) for p in pts]
        if not allowed:
            return singles
        return [r for r in singles if clip(r, allowed)]
    r = (pts[0], pts[-1])
    if not allowed:
        return [r]
    return _keep_logged(clip(r, allowed), pts)
