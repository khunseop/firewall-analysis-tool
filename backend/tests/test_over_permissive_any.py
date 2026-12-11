"""출발지·목적지 'any'는 인덱스에 주소 행이 없다(다른 분석과 같은 규칙: 행 없음 = any).
과허용 분석이 이를 범위 0으로 계산해 가장 넓은 정책이 가장 좁게 보이던 문제."""
from types import SimpleNamespace as NS

from app.services.analysis.over_permissive import OverPermissiveAnalyzer, IPV4_ALL

def _sizes(policy):
    a = OverPermissiveAnalyzer.__new__(OverPermissiveAnalyzer)
    return a._policy_sizes(policy)


def test_any_address_is_full_ipv4_range():
    p = NS(source="any", destination="Host_A", address_members=[
        NS(direction="destination", ip_start=10, ip_end=10),
    ], service_members=[])
    src, dst, _ = _sizes(p)
    assert src == IPV4_ALL == 2 ** 32 and dst == 1


def test_any_among_other_names_is_still_full_range():
    p = NS(source="Host_A, Any", destination="any", address_members=[
        NS(direction="source", ip_start=10, ip_end=10),
    ], service_members=[])
    assert _sizes(p)[:2] == (IPV4_ALL, IPV4_ALL)


def test_fqdn_only_address_stays_zero():
    # FQDN처럼 범위로 못 바꾸는 주소만 있으면 any가 아니다 — 0 유지
    p = NS(source="www.example.com", destination="Host_A", address_members=[
        NS(direction="source", ip_start=None, ip_end=None),
        NS(direction="destination", ip_start=10, ip_end=10),
    ], service_members=[])
    assert _sizes(p)[0] == 0


# ── 판정 기준: 범위 숫자만 나열하면 2,799건 전부가 '과허용'으로 보인다 ──
from app.services.analysis.over_permissive import assess_risk, sort_by_risk


def test_narrow_allow_policy_has_no_flags():
    assert assess_risk(1, 256, 2, "allow") == []


def test_any_and_wide_ranges_are_flagged():
    flags = assess_risk(IPV4_ALL, 65536, 1000, "allow")
    assert flags == ["출발지 any", "목적지 /16 이상", "서비스 1,000포트 이상"]


def test_just_below_thresholds_is_not_flagged():
    assert assess_risk(65535, 65535, 999, "allow") == []


def test_deny_policy_is_never_over_permissive():
    assert assess_risk(IPV4_ALL, IPV4_ALL, 65536, "deny") == []


def test_sort_puts_most_flags_first_then_seq():
    rows = [
        {"risk_flags": [], "policy": NS(seq=1)},
        {"risk_flags": ["출발지 any"], "policy": NS(seq=3)},
        {"risk_flags": ["출발지 any", "목적지 any"], "policy": NS(seq=5)},
        {"risk_flags": ["목적지 any"], "policy": NS(seq=2)},
    ]
    assert [r["policy"].seq for r in sort_by_risk(rows)] == [5, 2, 3, 1]
