"""IPv4 정수 변환과 구간 유틸."""

import ipaddress


def ip_to_int(s: str) -> int:
    try:
        return int(ipaddress.IPv4Address(s.strip()))
    except ipaddress.AddressValueError as e:
        raise ValueError(str(e)) from e


def int_to_ip(n: int) -> str:
    return str(ipaddress.IPv4Address(n))


def merge_ranges(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """겹치거나 맞닿은 구간을 합쳐 정렬해 돌려준다."""
    out: list[tuple[int, int]] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1] + 1:
            if e > out[-1][1]:
                out[-1] = (out[-1][0], e)
        else:
            out.append((s, e))
    return out


def clip(r: tuple[int, int], allowed: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """r과 allowed 각 구간의 교집합만 돌려준다."""
    out = []
    for s, e in allowed:
        lo, hi = max(r[0], s), min(r[1], e)
        if lo <= hi:
            out.append((lo, hi))
    return out


def range_to_cidrs(start: int, end: int) -> list[tuple[int, int]]:
    """구간을 정확히 같은 IP를 덮는 최소 개수의 CIDR 블록(시작, 끝)으로 나눈다."""
    out = []
    while start <= end:
        size = start & -start if start else 2**32
        while size > end - start + 1:
            size >>= 1
        out.append((start, start + size - 1))
        start += size
    return out


def range_to_literal(start: int, end: int) -> str:
    """단일 IP / CIDR(구간이 정확히 한 블록일 때) / 'a-b' 문자열."""
    if start == end:
        return int_to_ip(start)
    size = end - start + 1
    if size & (size - 1) == 0 and start % size == 0:
        return f"{int_to_ip(start)}/{32 - (size.bit_length() - 1)}"
    return f"{int_to_ip(start)}-{int_to_ip(end)}"


def literal_to_ranges(token: str) -> list[tuple[int, int]]:
    token = token.strip()
    if "/" in token:
        net = ipaddress.IPv4Network(token, strict=False)
        return [(int(net.network_address), int(net.broadcast_address))]
    if "-" in token:
        a, b = token.split("-", 1)
        s, e = ip_to_int(a), ip_to_int(b)
        if s > e:
            raise ValueError(f"잘못된 구간: {token}")
        return [(s, e)]
    n = ip_to_int(token)
    return [(n, n)]
