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
