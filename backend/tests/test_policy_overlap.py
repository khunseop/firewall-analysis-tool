"""policy_overlap(영향분석·삽입검증 공유)과 member_resolver(인덱서·가상정책 공유)의 판정 규칙 고정 테스트.

정책은 실제 인덱싱 경로(compute_policy_member_rows)로 멤버를 만들어 판정한다.
"""
from types import SimpleNamespace as NS

import pytest

from app.services.analysis.policy_overlap import (
    describe_overlap,
    member_ranges_overlap,
    overlap_details,
    policies_overlap,
    ranges_overlap,
    services_overlap,
    applications_overlap,
)
from app.services.policy_builder.member_resolver import (
    GROUP_MARKER_PREFIX,
    compute_policy_member_rows,
    merge_ip_ranges,
)


def policy(src="any", dst="any", svc="any", app="any", addr_map=None, svc_map=None):
    addr_rows, svc_rows = compute_policy_member_rows(src, dst, svc, addr_map or {}, svc_map or {})
    return NS(
        address_members=[NS(**{"token": None, **r}) for r in addr_rows],
        service_members=[NS(**r) for r in svc_rows],
        application=app,
    )


# ── 기본 범위 판정 ─────────────────────────────────────────────

def test_ranges_touching_overlap_but_adjacent_do_not():
    assert ranges_overlap((10, 20), (20, 30))
    assert not ranges_overlap((10, 20), (21, 30))


def test_services_need_same_protocol_unless_any():
    assert not services_overlap(("tcp", 80, 80), ("udp", 80, 80))
    assert services_overlap(("any", 0, 65535), ("udp", 53, 53))
    assert services_overlap(("tcp", 1, 1024), ("tcp", 443, 443))


def test_applications_any_or_blank_overlaps_everything():
    assert applications_overlap("any", "ssl")
    assert applications_overlap("", "ssl")
    assert applications_overlap("ssl, web-browsing", "WEB-BROWSING")
    assert not applications_overlap("ssl", "dns")


# ── 정책 단위 판정 ─────────────────────────────────────────────

def test_specific_policies_overlap_on_all_dimensions():
    a = policy("10.0.0.0/24", "192.168.1.10", "tcp/443")
    b = policy("10.0.0.5", "192.168.1.0/24", "tcp/400-500")
    assert policies_overlap(a, b)


def test_one_disjoint_dimension_means_no_overlap():
    a = policy("10.0.0.0/24", "192.168.1.10", "tcp/443", app="ssl")
    assert not policies_overlap(a, policy("10.0.1.0/24", "192.168.1.10", "tcp/443"))
    assert not policies_overlap(a, policy("10.0.0.0/24", "192.168.1.11", "tcp/443"))
    assert not policies_overlap(a, policy("10.0.0.0/24", "192.168.1.10", "udp/443"))
    assert not policies_overlap(a, policy("10.0.0.0/24", "192.168.1.10", "tcp/443", app="dns"))
    assert policies_overlap(a, policy("10.0.0.0/24", "192.168.1.10", "tcp/443"))  # 애플리케이션 any는 겹침


@pytest.mark.parametrize("any_word", ["any", "Any", "ANY"])
def test_address_any_overlaps_specific_address(any_word):
    """주소 any는 인덱스에 'any' 토큰으로 남는다 — 전체 범위로 보고 겹침으로 판정해야 한다."""
    specific = policy("10.1.1.1", "10.0.0.1", "tcp/80")
    assert policies_overlap(policy(any_word, "10.0.0.1", "tcp/80"), specific)
    assert policies_overlap(specific, policy(any_word, "10.0.0.1", "tcp/80"))
    assert policies_overlap(policy("10.1.1.1", any_word, "tcp/80"), specific)


def test_deny_any_any_overlaps_new_specific_allow():
    """가장 흔한 정리 정책(any→any deny)은 모든 허용 정책과 겹친다."""
    assert policies_overlap(policy("any", "any", "any"), policy("10.1.1.1", "10.2.2.2", "tcp/22"))


def test_address_any_does_not_rescue_other_disjoint_dimension():
    assert not policies_overlap(policy("any", "10.0.0.1", "tcp/80"), policy("10.1.1.1", "10.0.0.2", "tcp/80"))


def test_fqdn_matches_only_same_fqdn():
    a = policy("10.0.0.1", "api.example.com", "tcp/443")
    assert policies_overlap(a, policy("10.0.0.1", "api.example.com", "tcp/443"))
    assert not policies_overlap(a, policy("10.0.0.1", "www.example.com", "tcp/443"))
    # FQDN과 IP는 비교할 수 없으므로 겹치지 않는 것으로 본다(현재 규칙)
    assert not policies_overlap(a, policy("10.0.0.1", "10.9.9.9", "tcp/443"))


def test_member_ranges_overlap_treats_empty_virtual_condition_as_any():
    target = policy("10.1.1.1", "10.0.0.1", "tcp/80")
    assert member_ranges_overlap([], [(167772161, 167772161)], [("tcp", 80, 80)], "any", target)
    assert not member_ranges_overlap([], [(167772162, 167772162)], [("tcp", 80, 80)], "any", target)


def test_describe_overlap_lists_intersection_values():
    a = policy("10.0.0.0/24", "192.168.1.10", "tcp/443")
    b = policy("10.0.0.128/25", "192.168.1.10", "tcp/443")
    text = describe_overlap(overlap_details(a, b))
    assert text == "겹치는 조건 — 출발지 10.0.0.128~10.0.0.255, 목적지 192.168.1.10, 서비스 tcp/443"


def test_describe_overlap_omits_address_any_and_shows_service():
    text = describe_overlap(overlap_details(policy("any", "any", "any"), policy("10.0.0.1", "10.0.0.2", "any")))
    assert text == "겹치는 조건 — 서비스 any"


# ── member_resolver ───────────────────────────────────────────

def test_merge_ip_ranges_joins_adjacent_and_overlapping():
    merged = merge_ip_ranges({"10.0.0.0/25", "10.0.0.128/25", "10.0.0.200", "10.0.2.1"})
    assert merged == [(167772160, 167772415), (167772673, 167772673)]


def test_reversed_ip_range_is_normalized():
    rows, _ = compute_policy_member_rows("10.0.0.9-10.0.0.1", "any", "any", {}, {})
    assert rows[0]["ip_start"] == 167772161 and rows[0]["ip_end"] == 167772169


def test_unparsable_addresses_become_unknown_tokens():
    rows, _ = compute_policy_member_rows("2001:db8::1,host.example.com", "any", "any", {}, {})
    src = {r["token"] for r in rows if r["direction"] == "source"}
    assert src == {"2001:db8::1", "host.example.com"}
    assert all(r["token_type"] == "unknown" and r["ip_start"] is None for r in rows)


def test_objects_and_empty_groups_are_resolved_from_maps():
    addr_map = {"WEB": {"10.0.0.1", "10.0.0.2"}, "EMPTY_GRP": {f"{GROUP_MARKER_PREFIX}EMPTY_GRP"}}
    rows, _ = compute_policy_member_rows("WEB,EMPTY_GRP", "any", "any", addr_map, {})
    src = [r for r in rows if r["direction"] == "source"]
    assert {"ip_start": 167772161, "ip_end": 167772162} == {k: src[0][k] for k in ("ip_start", "ip_end")}
    assert any(r.get("token") == "EMPTY_GRP" for r in src)


def test_services_parse_ranges_and_drop_non_port_tokens():
    _, svc = compute_policy_member_rows("any", "any", "tcp/8000-8080,udp/53,application-default", {}, {})
    assert sorted((r["protocol"], r["port_start"], r["port_end"]) for r in svc) == [
        ("tcp", 8000, 8080), ("udp", 53, 53),
    ]


# ── 사용처: 신규 정책 삽입 검증 ───────────────────────────────

def _rule(pid, action, src, dst, svc):
    p = policy(src, dst, svc)
    p.id, p.rule_name, p.action, p.seq = pid, f"r{pid}", action, pid
    return p


def test_insertion_below_deny_any_any_reports_blocking():
    from app.services.policy_builder.insertion_analyzer import _find_conflicts

    cleanup = _rule(1, "deny", "any", "any", "any")
    new_allow = _rule(None, "allow", "10.1.1.1", "10.2.2.2", "tcp/22")
    conflicts = _find_conflicts([cleanup], [new_allow], insertion_index=1)
    assert [(c.conflict_type, c.conflicting_policy_id) for c in conflicts] == [("blocking", 1)]


def test_insertion_above_unrelated_specific_policy_has_no_conflict():
    from app.services.policy_builder.insertion_analyzer import _find_conflicts

    other = _rule(1, "allow", "10.9.9.9", "10.8.8.8", "tcp/22")
    new_allow = _rule(None, "allow", "10.1.1.1", "10.2.2.2", "tcp/22")
    assert _find_conflicts([other], [new_allow], insertion_index=0) == []
