"""정책 비교 순수 함수 — 값·범위를 A에만 / 공통 / B에만으로 나누고 출처 정책을 추적한다."""
from app.services.policy_compare import (
    diff_ranges, diff_values, format_ip_range, format_port_range, split_values,
)

ANY = (0, 4294967295)


def test_split_values():
    assert split_values(" a, b ,a,,") == ["a", "b"]
    assert split_values(None) == []


def test_diff_values():
    r = diff_values(["h1", "h2"], {10: ["h2", "h3"], 11: ["h3"]})
    assert r["only_a"] == ["h1"]
    assert r["common"] == [{"value": "h2", "sources": [10]}]
    assert r["only_b"] == [{"value": "h3", "sources": [10, 11]}]


def test_diff_ranges_any_vs_part():
    r = diff_ranges([ANY], {10: [(167837952, 167838207)]})   # any vs 10.1.1.0/24
    assert r["common"] == [{"range": (167837952, 167838207), "sources": [10]}]
    assert r["only_a"] == [(0, 167837951), (167838208, 4294967295)]
    assert r["only_b"] == []


def test_diff_ranges_sources_split():
    r = diff_ranges([(10, 20)], {1: [(15, 30)], 2: [(25, 40)]})
    assert r["common"] == [{"range": (15, 20), "sources": [1]}]
    assert r["only_b"] == [
        {"range": (21, 24), "sources": [1]},
        {"range": (25, 30), "sources": [1, 2]},
        {"range": (31, 40), "sources": [2]},
    ]
    assert r["only_a"] == [(10, 14)]


def test_diff_ranges_overlapping_inputs_are_merged():
    r = diff_ranges([(1, 5), (4, 10)], {1: [(1, 10)]})
    assert r["common"] == [{"range": (1, 10), "sources": [1]}]
    assert r["only_a"] == [] and r["only_b"] == []


def test_format_ip_range():
    assert format_ip_range(167837957, 167837957) == "10.1.1.5"
    assert format_ip_range(167837952, 167838207) == "10.1.1.0/24"
    assert format_ip_range(167837957, 167837960) == "10.1.1.5-10.1.1.8"
    assert format_ip_range(*ANY) == "any"


def test_format_port_range():
    assert format_port_range("tcp", 443, 443) == "tcp/443"
    assert format_port_range("udp", 1000, 2000) == "udp/1000-2000"
    assert format_port_range("udp", 0, 65535) == "udp/any"
