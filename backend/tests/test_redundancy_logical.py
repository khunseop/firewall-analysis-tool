"""포함 관계 중복 분석(_find_logical_sets) 테스트.

앞선(상위) 허용 정책이 뒤 정책의 조건을 모두 덮으면 뒤 정책은 영원히 매칭되지 않으므로 중복(LOWER)이다.
"""
from types import SimpleNamespace

from app.models.analysis import RedundancyPolicySetType
from app.services.analysis.redundancy import RedundancyAnalyzer

IP = {"10.0.0.0/8": (167772160, 184549375), "10.1.0.0/16": (167837696, 167903231), "10.1.1.0/24": (167837952, 167838207),
      "20.0.0.0/8": (335544320, 352321535)}


def _addr(direction, cidr):
    s, e = IP[cidr]
    return SimpleNamespace(direction=direction, ip_start=s, ip_end=e, token=cidr, token_type="ipv4_range")


def _svc(proto, start, end):
    return SimpleNamespace(protocol=proto, port_start=start, port_end=end, token=f"{proto}/{start}", token_type="proto_port")


def _policy(pid, src="10.0.0.0/8", dst="20.0.0.0/8", svc=("tcp", 443, 443), app="any", from_zone="trust", to_zone="untrust"):
    return SimpleNamespace(
        id=pid, address_members=[_addr("source", src), _addr("destination", dst)], service_members=[_svc(*svc)],
        user="any", application=app, vsys="vsys1", security_profile=None, category="any",
        from_zone=from_zone, to_zone=to_zone,
    )


def _sets(policies):
    analyzer = RedundancyAnalyzer.__new__(RedundancyAnalyzer)
    analyzer.task = SimpleNamespace(id=1)
    analyzer.vendor = "paloalto"
    out = analyzer._find_logical_sets(policies)
    return [(r.policy_id, r.type) for r in out]


UPPER, LOWER = RedundancyPolicySetType.UPPER, RedundancyPolicySetType.LOWER


def test_narrower_policy_below_wider_one_is_redundant():
    assert _sets([_policy(1, src="10.0.0.0/8"), _policy(2, src="10.1.1.0/24")]) == [(1, UPPER), (2, LOWER)]


def test_wider_policy_below_narrower_one_is_not_redundant():
    assert _sets([_policy(1, src="10.1.1.0/24"), _policy(2, src="10.0.0.0/8")]) == []


def test_identical_policies_are_redundant():
    assert _sets([_policy(1), _policy(2)]) == [(1, UPPER), (2, LOWER)]


def test_any_protocol_service_is_not_covered_by_tcp_only_service():
    assert _sets([_policy(1, svc=("tcp", 0, 65535)), _policy(2, svc=("any", 0, 65535))]) == []


def test_different_zone_is_not_redundant():
    assert _sets([_policy(1, from_zone="trust"), _policy(2, src="10.1.1.0/24", from_zone="dmz")]) == []


def test_any_zone_covers_specific_zone():
    assert _sets([_policy(1, from_zone="any"), _policy(2, from_zone="dmz")]) == [(1, UPPER), (2, LOWER)]


def test_application_subset_is_covered():
    assert _sets([_policy(1, app="ssl,web-browsing"), _policy(2, app="ssl")]) == [(1, UPPER), (2, LOWER)]
