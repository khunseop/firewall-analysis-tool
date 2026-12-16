"""포트 축약."""
import random

import pytest

from app.services.wide_policy.aggregate import port_ranges
from app.services.wide_policy.ipnum import merge_ranges


def test_random_port_range_clipped():
    assert port_ranges({40000, 50000}, [(1024, 45000), (49000, 65535)], True) == [(40000, 45000), (49000, 50000)]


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
