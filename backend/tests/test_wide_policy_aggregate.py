"""주소·포트 축약 (A /24 기본, B 단계 확대)."""
import random

import pytest

from app.services.wide_policy.aggregate import aggregate, port_ranges, widen
from app.services.wide_policy.ipnum import ip_to_int, merge_ranges

ANY = [(0, 2**32 - 1)]


def ip(s):
    return ip_to_int(s)


# --- 브리프 테스트 ---

def test_a_merges_to_24_when_inside_any():
    assert aggregate({ip("10.1.1.1"), ip("10.1.1.9")}, ANY, 24) == [(ip("10.1.1.0"), ip("10.1.1.255"))]


def test_a_keeps_single_ip_alone():
    assert aggregate({ip("10.1.1.1")}, ANY, 24) == [(ip("10.1.1.1"), ip("10.1.1.1"))]


def test_a_clips_to_original_range():
    allowed = [(ip("10.1.1.10"), ip("10.1.1.50"))]
    assert aggregate({ip("10.1.1.11"), ip("10.1.1.20")}, allowed, 24) == allowed


def test_a_drops_clipped_piece_without_logged_ip():
    allowed = [(ip("10.1.1.0"), ip("10.1.1.9")), (ip("10.1.1.100"), ip("10.1.1.120"))]
    assert aggregate({ip("10.1.1.1"), ip("10.1.1.5")}, allowed, 24) == [(ip("10.1.1.0"), ip("10.1.1.9"))]


def test_b_stops_at_target():
    src = {ip(f"10.1.{i}.1") for i in range(8)} | {ip(f"10.1.{i}.2") for i in range(8)}
    s, d = widen(src, {ip("10.9.9.9")}, ANY, ANY, target=3)
    assert len(s) + len(d) <= 3


def test_b_never_exceeds_allowed():
    allowed = [(ip("10.1.0.0"), ip("10.1.3.255"))]
    s, _ = widen({ip("10.1.0.1"), ip("10.1.0.2"), ip("10.1.3.1"), ip("10.1.3.2")}, {ip("1.1.1.1")}, allowed, ANY, target=None)
    assert all(allowed[0][0] <= a and b <= allowed[0][1] for a, b in s)


def test_random_port_range_clipped():
    assert port_ranges({40000, 50000}, [(1024, 45000), (49000, 65535)], True) == [(40000, 45000), (49000, 50000)]


# --- 컨트롤러 판정 보강 ---

def test_aggregate_empty_ips():
    assert aggregate(set(), ANY, 24) == []
    assert aggregate(set(), [], 24) == []


def test_single_ip_per_block_at_any_prefix():
    # R1: 블록 안 IP가 하나면 단일 IP 범위 (/20에서도)
    assert aggregate({ip("10.1.1.1"), ip("10.2.0.5")}, ANY, 20) == [
        (ip("10.1.1.1"), ip("10.1.1.1")), (ip("10.2.0.5"), ip("10.2.0.5"))]


def test_aggregate_at_16_and_adjacent_blocks_merge():
    got = aggregate({ip("10.1.0.1"), ip("10.1.200.1"), ip("10.2.0.1"), ip("10.2.0.2")}, ANY, 16)
    assert got == [(ip("10.1.0.0"), ip("10.2.255.255"))]


def test_widen_returns_a_result_when_target_already_met():
    src = {ip("10.1.1.1"), ip("10.1.1.2"), ip("10.1.3.1"), ip("10.1.3.2")}
    s, d = widen(src, {ip("1.1.1.1")}, ANY, ANY, target=3)
    assert s == aggregate(src, ANY, 24)
    assert d == [(ip("1.1.1.1"), ip("1.1.1.1"))]


def test_widen_without_target_goes_to_16():
    src = {ip("10.1.1.1"), ip("10.1.1.2"), ip("10.1.3.1"), ip("10.1.3.2")}
    s, _ = widen(src, {ip("1.1.1.1")}, ANY, ANY, target=None)
    assert s == [(ip("10.1.0.0"), ip("10.1.255.255"))]


def test_widen_best_effort_when_target_unreachable():
    src = {ip(f"10.{i}.0.1") for i in range(0, 20, 2)} | {ip(f"10.{i}.0.2") for i in range(0, 20, 2)}
    s, d = widen(src, {ip("1.1.1.1")}, ANY, ANY, target=2)
    assert s == aggregate(src, ANY, 16)
    assert len(s) == 10


def test_widen_widens_larger_side_first():
    # 출발지도 /23에서 1개로 줄 수 있지만, 목적지가 먼저 넓어져 목표에 닿으면 출발지는 그대로
    src = {ip("10.1.1.1"), ip("10.1.1.2"), ip("10.1.3.1"), ip("10.1.3.2")}  # /24 2개, /23에서 1개
    dst = {ip("20.0.1.1"), ip("20.0.1.2"), ip("20.0.3.1"), ip("20.0.3.2"),
           ip("20.0.9.1"), ip("20.0.9.2")}  # /24 3개, /23에서 2개
    s24, d24 = aggregate(src, ANY, 24), aggregate(dst, ANY, 24)
    assert (len(s24), len(d24)) == (2, 3)
    s, d = widen(src, dst, ANY, ANY, target=4)
    assert s == s24
    assert d == aggregate(dst, ANY, 23)


def test_port_ranges_single_ports():
    assert port_ranges({443, 80, 81}, [], False) == [(80, 80), (81, 81), (443, 443)]


def test_port_ranges_any_service_as_range():
    assert port_ranges({40000, 50000, 45000}, [], True) == [(40000, 50000)]


def test_port_ranges_empty():
    assert port_ranges(set(), [], True) == []
    assert port_ranges(set(), [(1, 10)], False) == []


# --- 성질 검사 ---

def _check(out, ips, allowed):
    for a, b in out:
        assert a <= b
        assert any(s <= a and b <= e for s, e in allowed), (a, b)
        assert any(a <= x <= b for x in ips), (a, b)
    for x in ips:
        assert any(a <= x <= b for a, b in out), x
    assert out == sorted(out)


def _random_case(rng):
    base = rng.randrange(0, 2**32 - 2**20)
    allowed = []
    for _ in range(rng.randint(1, 6)):
        s = base + rng.randrange(0, 2**20)
        allowed.append((s, min(s + rng.randrange(0, 2**14), 2**32 - 1)))
    allowed = merge_ranges(allowed)
    ips = set()
    for _ in range(rng.randint(1, 40)):
        s, e = rng.choice(allowed)
        ips.add(rng.randint(s, e))
    return ips, allowed


@pytest.mark.parametrize("seed", range(60))
def test_property_aggregate_and_widen(seed):
    rng = random.Random(seed)
    sips, sallowed = _random_case(rng)
    dips, dallowed = _random_case(rng)
    if seed % 5 == 0:
        dallowed = ANY
    for p in range(16, 25):
        _check(aggregate(sips, sallowed, p), sips, sallowed)
    for target in (None, 2, 5, 1000):
        s, d = widen(sips, dips, sallowed, dallowed, target)
        _check(s, sips, sallowed)
        _check(d, dips, dallowed)


@pytest.mark.parametrize("seed", range(30))
def test_property_port_ranges(seed):
    rng = random.Random(seed)
    allowed = merge_ranges([(a, min(a + rng.randrange(0, 3000), 65535))
                            for a in (rng.randrange(1, 65536) for _ in range(rng.randint(1, 5)))])
    ports = set()
    for _ in range(rng.randint(1, 20)):
        s, e = rng.choice(allowed)
        ports.add(rng.randint(s, e))
    for as_range in (True, False):
        out = port_ranges(ports, allowed, as_range)
        _check(out, ports, allowed)
        if not as_range:
            assert len(out) == len(ports)
