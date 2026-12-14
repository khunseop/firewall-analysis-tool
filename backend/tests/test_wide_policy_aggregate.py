"""주소·포트 축약 (prefix 블록 축약)."""
import random

import pytest

from app.services.wide_policy.aggregate import aggregate, port_ranges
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


def test_aggregate_clips_wide_block_to_allowed():
    allowed = [(ip("10.1.0.0"), ip("10.1.3.255"))]
    got = aggregate({ip("10.1.0.1"), ip("10.1.0.2"), ip("10.1.3.1"), ip("10.1.3.2")}, allowed, 16)
    assert got == allowed


def test_aggregate_at_16_and_adjacent_blocks_merge():
    got = aggregate({ip("10.1.0.1"), ip("10.1.200.1"), ip("10.2.0.1"), ip("10.2.0.2")}, ANY, 16)
    assert got == [(ip("10.1.0.0"), ip("10.2.255.255"))]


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
def test_property_aggregate(seed):
    rng = random.Random(seed)
    sips, sallowed = _random_case(rng)
    dips, dallowed = _random_case(rng)
    if seed % 5 == 0:
        dallowed = ANY
    for p in [*range(16, 25), 32]:
        _check(aggregate(sips, sallowed, p), sips, sallowed)
        _check(aggregate(dips, dallowed, p), dips, dallowed)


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
