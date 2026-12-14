import pytest

from app.services.wide_policy.ipnum import (
    clip, int_to_ip, ip_to_int, literal_to_ranges, merge_ranges, range_to_literal,
)


def test_range_to_literal_forms():
    assert range_to_literal(ip_to_int("10.1.1.7"), ip_to_int("10.1.1.7")) == "10.1.1.7"
    assert range_to_literal(ip_to_int("10.1.1.0"), ip_to_int("10.1.1.255")) == "10.1.1.0/24"
    assert range_to_literal(ip_to_int("10.1.1.10"), ip_to_int("10.1.1.50")) == "10.1.1.10-10.1.1.50"


def test_clip_returns_intersections_only():
    allowed = [(ip_to_int("10.1.1.10"), ip_to_int("10.1.1.50"))]
    assert clip((ip_to_int("10.1.1.0"), ip_to_int("10.1.1.255")), allowed) == allowed


def test_clip_disjoint_is_empty():
    assert clip((1, 5), [(10, 20)]) == []


def test_literal_roundtrip():
    assert literal_to_ranges("10.1.1.0/24") == [(ip_to_int("10.1.1.0"), ip_to_int("10.1.1.255"))]
    assert literal_to_ranges("10.1.1.7") == [(ip_to_int("10.1.1.7"),) * 2]
    assert literal_to_ranges("10.1.1.10-10.1.1.50") == [(ip_to_int("10.1.1.10"), ip_to_int("10.1.1.50"))]


def test_ip_int_roundtrip_and_errors():
    assert int_to_ip(ip_to_int("192.168.0.1")) == "192.168.0.1"
    for bad in ("fe80::1", "1.2.3", "abc", ""):
        with pytest.raises(ValueError):
            ip_to_int(bad)


def test_merge_ranges_merges_overlap_and_adjacent():
    assert merge_ranges([(10, 20), (1, 5), (6, 8), (15, 30)]) == [(1, 8), (10, 30)]
    assert merge_ranges([]) == []


def test_non_cidr_aligned_range_uses_dash():
    # 10.1.1.1-10.1.1.2 is not a single CIDR block
    assert range_to_literal(ip_to_int("10.1.1.1"), ip_to_int("10.1.1.2")) == "10.1.1.1-10.1.1.2"
