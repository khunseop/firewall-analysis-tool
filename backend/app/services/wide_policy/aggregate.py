"""포트 축약. (주소 축약·분할은 split.py)

결과는 항상 원 정책 허용 범위(allowed) 안에 있고, 로그 포트를 하나도 빠뜨리지 않으며,
로그가 하나도 없는 조각은 남기지 않는다.
"""

from bisect import bisect_left

from app.services.wide_policy.ipnum import clip

Range = tuple[int, int]


def _has_point(sorted_pts: list[int], r: Range) -> bool:
    i = bisect_left(sorted_pts, r[0])
    return i < len(sorted_pts) and sorted_pts[i] <= r[1]


def _keep_logged(pieces: list[Range], sorted_pts: list[int]) -> list[Range]:
    return [p for p in pieces if _has_point(sorted_pts, p)]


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
