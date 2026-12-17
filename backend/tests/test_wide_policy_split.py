"""객체 한도에 맞춘 분할·축약 (분할 먼저, 넓히기는 덩어리별로 필요한 만큼만)."""
import random
import time

import pytest

from app.services.wide_policy.ipnum import ip_to_int, merge_ranges, range_to_cidrs
from app.services.wide_policy.split import Part, plan_bucket
from app.services.wide_policy.types import Flow, Limits, PolicyScope

FULL = (0, 2**32 - 1)
SCOPE_ANY = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="R")


def ip(s):
    return ip_to_int(s)


def _flow(src, dst, port=443):
    return Flow("", "", ip(src), ip(dst), "tcp", port, "")


def _cidrs(ranges):
    """병합 후 CIDR로 나눈 정규형(겹침 없음, 범위 객체 없음)."""
    return [c for a, b in merge_ranges(ranges) for c in range_to_cidrs(a, b)]


def _assert_objects(objs, allowed):
    """정렬·겹침 없음, 그리고 CIDR이거나 원 정책 범위 경계에 닿은 범위 객체."""
    allowed = merge_ranges(allowed)
    starts, ends = {a for a, _ in allowed if a % 256}, {b for _, b in allowed if (b + 1) % 256}
    assert objs == sorted(objs) and all(x[1] < y[0] for x, y in zip(objs, objs[1:]))
    for a, b in objs:
        assert len(range_to_cidrs(a, b)) == 1 or a in starts or b in ends, (a, b)


def _count(part: Part) -> int:
    return len(part.sources) + len(part.destinations)


# --- Limits ---

def test_limits_defaults_and_round_trip():
    lim = Limits(class_c=False)
    assert (lim.max_objects, lim.max_split, lim.auto_widen) == (500, 5, True)
    assert Limits.from_dict(lim.to_dict()) == lim
    assert Limits.from_dict({}) == Limits()
    assert Limits.from_dict({"max_split": 3}) == Limits(max_split=3)


def test_single_ips_merge_adjacent():
    flows = [_flow(x, "20.0.0.1") for x in ("10.0.0.1", "10.0.0.2", "10.0.0.9")]
    # .1-.2는 CIDR 하나로 안 되므로 단일 IP 두 개(범위 객체 대신 CIDR)
    assert plan_bucket(flows, SCOPE_ANY, Limits(class_c=False))[0].sources == [
        (ip("10.0.0.1"), ip("10.0.0.1")), (ip("10.0.0.2"), ip("10.0.0.2")), (ip("10.0.0.9"), ip("10.0.0.9"))]
    flows = [_flow(x, "20.0.0.1") for x in ("10.0.0.2", "10.0.0.3")]
    assert plan_bucket(flows, SCOPE_ANY, Limits(class_c=False))[0].sources == [(ip("10.0.0.2"), ip("10.0.0.3"))]


def test_widened_block_clipped_and_drops_piece_without_logged_ip():
    allowed = [(ip("10.1.1.0"), ip("10.1.1.9")), (ip("10.1.1.100"), ip("10.1.1.120"))]
    scope = PolicyScope(src=allowed, dst=[FULL], service_any=True, rule_name="R")
    flows = [_flow(f"10.1.1.{i}", "20.0.0.1") for i in (1, 3, 5)]
    parts = plan_bucket(flows, scope, Limits(class_c=False, max_objects=2, max_split=1))
    assert parts[0].sources == [(ip("10.1.1.0"), ip("10.1.1.9"))] and not parts[0].over_limit


# --- plan_bucket ---

def test_empty_bucket_has_no_parts():
    assert plan_bucket([], SCOPE_ANY, Limits(class_c=False)) == []


def test_small_bucket_stays_single_ips():
    flows = [_flow("10.1.1.1", "20.0.0.1"), _flow("10.1.1.9", "20.0.0.5"), _flow("10.2.0.1", "20.0.0.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False))
    assert len(parts) == 1
    p = parts[0]
    assert p.prefix == 32 and p.over_limit is False
    assert p.sources == [(ip("10.1.1.1"),) * 2, (ip("10.1.1.9"),) * 2, (ip("10.2.0.1"),) * 2]
    assert p.destinations == [(ip("20.0.0.1"),) * 2, (ip("20.0.0.5"),) * 2]
    assert sorted(p.flows) == sorted(flows)


def test_prefers_split_single_ips_over_widening():
    # 단일 IP로 6객체 > 4 → 넓히지 않고 2개 정책으로 나눈다(분할 먼저)
    flows = [_flow("10.1.1.1", "20.0.0.1"), _flow("10.1.2.1", "20.0.1.1"), _flow("10.1.3.1", "20.0.2.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=4))
    assert [p.prefix for p in parts] == [32, 32] and not any(p.over_limit for p in parts)


def test_600_sparse_sources_split_instead_of_24():
    flows = [_flow(f"10.1.{1 + i // 120}.{1 + 2 * (i % 120)}", "20.0.0.1") for i in range(600)]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False))
    assert len(parts) == 2 and all(p.prefix == 32 for p in parts)


def test_widens_only_dense_block_and_keeps_sparse_ips_single():
    # 빽빽한 10.1.1.x(50개)만 /24로 넓히고, 띄엄띄엄한 10.120.13.162/.211은 단일 IP로 둔다
    flows = [_flow(f"10.1.1.{1 + 2 * i}", "20.0.0.1") for i in range(50)]
    flows += [_flow("10.120.13.162", "20.0.0.1"), _flow("10.120.13.211", "20.0.0.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=10, max_split=1))
    assert len(parts) == 1 and not parts[0].over_limit and parts[0].prefix == 24
    assert parts[0].sources == [(ip("10.1.1.0"), ip("10.1.1.255")),
                                (ip("10.120.13.162"),) * 2, (ip("10.120.13.211"),) * 2]


def test_splits_single_ips_when_wider_does_not_help():
    # 멀리 떨어진 IP라 넓혀도 객체 수가 줄지 않음 → 같은 정책 수면 가장 좁은 단일 IP로 나눈다
    flows = [_flow("10.1.0.1", "20.1.0.1"), _flow("10.50.0.1", "20.50.0.1"), _flow("10.99.0.1", "20.99.0.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=4))
    assert [p.prefix for p in parts] == [32, 32]
    assert parts[0].flows == flows[:2] and parts[1].flows == flows[2:]
    assert parts[1].destinations == [(ip("20.99.0.1"),) * 2]


def test_no_widen_when_disabled_still_prefers_fewer_parts():
    flows = [_flow("10.1.1.1", "20.0.0.1"), _flow("10.1.2.1", "20.0.1.1"), _flow("10.1.3.1", "20.0.2.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=4, auto_widen=False))
    assert all(p.prefix in (32, 24) for p in parts)


def test_same_source_24_stays_in_one_part():
    # 10.1.1.x 두 개는 한 덩어리 — 한도 3이면 (2+1)로 한 Part, 다음 /24는 다른 Part
    flows = [_flow("10.1.1.1", "20.0.0.1"), _flow("10.1.1.200", "20.0.0.1"), _flow("10.1.2.1", "20.0.9.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=3, auto_widen=False))
    assert parts[0].prefix == 32
    srcs_by_part = [{f.src_ip >> 8 for f in p.flows} for p in parts]
    assert all(len(s) == 1 for s in srcs_by_part)
    assert [len(p.flows) for p in parts] == [2, 1]


def test_falls_back_to_24_when_split_exceeds_max():
    # 단일 IP: 출발지 4 + 목적지 1 = 5 > 3, 분할 1개만 허용 → /24: 출발지 1 + 목적지 1 = 2
    flows = [_flow(f"10.1.1.{i}", "20.0.0.1") for i in (1, 3, 5, 7)]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=3, max_split=1))
    assert len(parts) == 1
    assert parts[0].prefix == 24 and parts[0].over_limit is False
    assert parts[0].sources == [(ip("10.1.1.0"), ip("10.1.1.255"))]


def _wide_flows():
    # 서로 이웃하지 않는 출발지 /24 8개(각 2 IP) — /24에서는 8개, /23에서는 이어져 1개
    return [_flow(f"10.1.{b}.{h}", "20.0.0.1") for b in range(0, 16, 2) for h in (1, 9)]


def test_auto_widen_when_24_not_enough():
    parts = plan_bucket(_wide_flows(), SCOPE_ANY, Limits(class_c=False, max_objects=4, max_split=1))
    assert len(parts) == 1
    assert parts[0].prefix < 24 and parts[0].over_limit is False
    assert _count(parts[0]) <= 4


def test_no_widen_when_disabled():
    parts = plan_bucket(_wide_flows(), SCOPE_ANY, Limits(class_c=False, max_objects=4, max_split=1, auto_widen=False))
    assert len(parts) == 1
    assert parts[0].prefix == 24 and parts[0].over_limit is True
    assert _count(parts[0]) == 9


def test_unit_alone_over_limit_moves_to_next_level():
    # 첫 /24 덩어리 하나가 단일 IP로 5개 → 한도 4 초과(분할 여유가 있어도) → /24로 넘어감
    flows = [_flow(f"10.1.1.{i}", "20.0.0.1") for i in (1, 3, 5, 7)] + [_flow("10.1.2.1", "20.0.0.2")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=4, max_split=5))
    assert {p.prefix for p in parts} == {24}
    assert all(not p.over_limit for p in parts)
    assert sum(len(p.flows) for p in parts) == len(flows)


def test_unreachable_marks_over_limit_and_caps_parts():
    # 서로 다른 /16 출발지 30개 — /16까지 넓혀도 정책 1개당 2개 이하로는 불가
    flows = [_flow(f"10.{i}.0.1", f"20.{i}.0.1") for i in range(30)]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=2, max_split=3))
    assert len(parts) == 3
    assert all(p.over_limit for p in parts)
    assert all(p.prefix == 32 for p in parts)  # 넓혀도 줄지 않으니 넓히지 않는다
    assert [len(p.flows) for p in parts] == [10, 10, 10]
    assert sorted(f for p in parts for f in p.flows) == sorted(flows)


def test_fallback_with_fewer_units_than_max_split():
    flows = [_flow("10.1.1.1", f"20.{i}.0.1") for i in range(10)]  # 덩어리 1개, 목적지 10개
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=2, max_split=5))
    assert len(parts) == 1 and parts[0].over_limit and parts[0].prefix == 32


def test_fallback_part_within_limit_is_not_marked():
    # 덩어리 2개: 하나는 목적지가 많아 초과, 다른 하나는 작음 → 작은 쪽은 over_limit False
    flows = [_flow("10.1.1.1", f"20.{i}.0.1") for i in range(10)] + [_flow("10.2.1.1", "20.0.0.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=2, max_split=2))
    assert [p.over_limit for p in parts] == [True, False]


def test_parts_are_clipped_to_scope():
    scope = PolicyScope(src=[(ip("10.1.1.0"), ip("10.1.1.99"))], dst=[(ip("20.0.0.0"), ip("20.0.0.9"))],
                        service_any=True, rule_name="R")
    flows = [_flow(f"10.1.1.{i}", f"20.0.0.{i % 3}") for i in range(1, 40, 2)]
    parts = plan_bucket(flows, scope, Limits(class_c=False, max_objects=3, max_split=1))
    assert parts[0].prefix == 24
    assert parts[0].sources == [(ip("10.1.1.0"), ip("10.1.1.99"))]
    # 출발지는 원 정책 끝(.99)이 /24 선이 아니라 범위 그대로, 목적지 .0~.2는 CIDR(/31 + 단일)
    assert parts[0].destinations == [(ip("20.0.0.0"), ip("20.0.0.1")), (ip("20.0.0.2"), ip("20.0.0.2"))]


# --- 성질 ---

def _rand_ranges(rnd, lo, hi, n, max_len):
    out = []
    for _ in range(n):
        s = rnd.randint(lo, hi)
        out.append((s, min(hi, s + rnd.randint(0, max_len))))
    return merge_ranges(out)


def _inside(x, ranges):
    return any(a <= x <= b for a, b in ranges)


@pytest.mark.parametrize("seed", range(40))
def test_property_split_no_missing_no_over(seed):
    rnd = random.Random(seed)
    base = ip("10.0.0.0")
    scope = PolicyScope(
        src=_rand_ranges(rnd, base, base + 2**20, 4, 2**14),
        dst=_rand_ranges(rnd, base, base + 2**20, 4, 2**14),
        service_any=True, rule_name="R",
    )
    flows = []
    for _ in range(rnd.randint(1, 150)):
        s, d = rnd.choice(scope.src), rnd.choice(scope.dst)
        flows.append(Flow("", "", rnd.randint(*s), rnd.randint(*d), "tcp", 443, ""))
    limits = Limits(class_c=rnd.random() < 0.5, max_objects=rnd.choice([2, 3, 5, 10, 40, 100000]),
                    max_split=rnd.randint(1, 6), auto_widen=rnd.random() < 0.7)
    parts = plan_bucket(flows, scope, limits)

    assert 1 <= len(parts) <= limits.max_split
    assert sorted(f for p in parts for f in p.flows) == sorted(flows)  # 모든 통신이 정확히 한 Part
    keys = [{f.src_ip >> 8 for f in p.flows} for p in parts]
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            assert not keys[i] & keys[j]  # 같은 /24 출발지는 한 Part
    for p in parts:
        _assert_objects(p.sources, scope.src)
        _assert_objects(p.destinations, scope.dst)
        for a, b in p.sources:
            assert any(s <= a and b <= e for s, e in scope.src)
        for a, b in p.destinations:
            assert any(s <= a and b <= e for s, e in scope.dst)
        for f in p.flows:
            assert _inside(f.src_ip, p.sources) and _inside(f.dst_ip, p.destinations)
        assert p.over_limit == (_count(p) > limits.max_objects)
    if not any(p.over_limit for p in parts) and limits.max_objects == 100000 and not limits.class_c:
        assert [p.prefix for p in parts] == [32]


@pytest.mark.parametrize("seed", range(30))
def test_fits_without_widening_means_single_ips(seed):
    # 넓히지 않고 맞으면 주소는 로그 IP 그대로(이어진 것만 범위)
    rnd = random.Random(500 + seed)
    flows = [Flow("", "", ip("10.0.0.0") + rnd.randrange(2**12), ip("20.0.0.0") + rnd.randrange(2**12), "tcp", 1, "")
             for _ in range(rnd.randint(1, 60))]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False, max_objects=100000))
    assert len(parts) == 1 and parts[0].prefix == 32
    assert parts[0].sources == _cidrs([(f.src_ip, f.src_ip) for f in flows])


def test_large_bucket_performance():
    rnd = random.Random(42)
    flows = []
    for b in range(2000):
        net = ip("10.0.0.0") + ((b * 2) << 8)  # 이웃하지 않는 /24
        for _ in range(10):
            flows.append(Flow("", "", net + rnd.randrange(256), ip("20.0.0.0") + rnd.randrange(2**14),
                              "tcp", 443, ""))
    started = time.perf_counter()
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False))
    elapsed = time.perf_counter() - started
    print(f"plan_bucket 20,000 flows / 2,000 src /24: {elapsed:.2f}s, parts={len(parts)}, prefix={parts[0].prefix}")
    assert elapsed < 10
    assert sum(len(p.flows) for p in parts) == len(flows)
    assert len(parts) <= 5


# --- C클래스(/24) 단위로 열기 ---

def test_class_c_opens_whole_24_on_both_sides():
    flows = [_flow("10.1.1.5", "20.0.0.1"), _flow("10.1.1.9", "20.0.0.7"), _flow("10.1.2.3", "20.0.0.1")]
    [p] = plan_bucket(flows, SCOPE_ANY, Limits(class_c=True))
    assert p.sources == [(ip("10.1.1.0"), ip("10.1.1.255")), (ip("10.1.2.0"), ip("10.1.2.255"))]
    assert p.destinations == [(ip("20.0.0.0"), ip("20.0.0.255"))]
    assert p.prefix == 24


def test_class_c_clipped_to_policy_range_single_ip_stays_single():
    scope = PolicyScope(src=[(ip("10.1.1.5"), ip("10.1.1.5")), (ip("10.2.2.0"), ip("10.2.2.127"))],
                        dst=[FULL], service_any=True, rule_name="R")
    flows = [_flow("10.1.1.5", "20.0.0.1"), _flow("10.2.2.9", "20.0.0.1")]
    [p] = plan_bucket(flows, scope, Limits(class_c=True))
    assert p.sources == [(ip("10.1.1.5"), ip("10.1.1.5")), (ip("10.2.2.0"), ip("10.2.2.127"))]


def test_class_c_off_keeps_log_ips():
    flows = [_flow("10.1.1.5", "20.0.0.1")]
    [p] = plan_bucket(flows, SCOPE_ANY, Limits(class_c=False))
    assert p.sources == [(ip("10.1.1.5"), ip("10.1.1.5"))] and p.prefix == 32


def test_class_c_still_widens_when_over_limit():
    flows = [_flow(f"10.1.{i}.1", "20.0.0.1") for i in range(0, 8, 2)]  # 띄엄띄엄 /24 4개
    [p] = plan_bucket(flows, SCOPE_ANY, Limits(class_c=True, max_objects=2, max_split=1))
    assert len(p.sources) == 1 and p.prefix <= 21 and not p.over_limit


def test_objects_are_cidr_and_counted_as_cidr():
    # 맞닿았지만 /23로 정렬되지 않은 /24 두 개는 범위 하나가 아니라 /24 두 개
    flows = [_flow("10.1.1.5", "20.0.0.1"), _flow("10.1.2.3", "20.0.0.1")]
    [p] = plan_bucket(flows, SCOPE_ANY, Limits(class_c=True))
    assert p.sources == [(ip("10.1.1.0"), ip("10.1.1.255")), (ip("10.1.2.0"), ip("10.1.2.255"))]
    # /23로 정렬된 두 /24는 하나
    flows = [_flow("10.1.0.5", "20.0.0.1"), _flow("10.1.1.3", "20.0.0.1")]
    assert plan_bucket(flows, SCOPE_ANY, Limits(class_c=True))[0].sources == [(ip("10.1.0.0"), ip("10.1.1.255"))]
    # 한도는 CIDR 개수로 센다: 출발지 /24 2개 + 목적지 1개 = 3 > 2 → 분할 또는 넓힘
    flows = [_flow("10.1.1.5", "20.0.0.1"), _flow("10.1.2.3", "20.0.0.1")]
    parts = plan_bucket(flows, SCOPE_ANY, Limits(class_c=True, max_objects=2, max_split=1))
    assert all(_count(p) <= 2 for p in parts) and not any(p.over_limit for p in parts)


def test_range_object_only_where_original_policy_is_unaligned_range():
    # 원 정책이 /24 선에 맞는 범위면 경계에 닿아도 CIDR
    scope = PolicyScope(src=[(ip("10.0.0.0"), ip("10.0.255.255"))], dst=[FULL], service_any=True, rule_name="R")
    flows = [_flow(f"10.0.{i}.1", "20.0.0.1") for i in (0, 1, 2)]
    [p] = plan_bucket(flows, scope, Limits(class_c=True))
    assert p.sources == [(ip("10.0.0.0"), ip("10.0.1.255")), (ip("10.0.2.0"), ip("10.0.2.255"))]
    # 원 정책이 .7~.70처럼 열렸으면 그 모양 그대로 범위 객체 하나
    scope = PolicyScope(src=[(ip("10.0.0.7"), ip("10.0.0.70"))], dst=[FULL], service_any=True, rule_name="R")
    [p] = plan_bucket([_flow("10.0.0.9", "20.0.0.1")], scope, Limits(class_c=True))
    assert p.sources == [(ip("10.0.0.7"), ip("10.0.0.70"))]
