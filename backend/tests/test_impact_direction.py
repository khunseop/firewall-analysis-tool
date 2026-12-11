"""정책 이동 영향분석: 이동 방향에 따라 영향 유형이 달라지는 규칙.

정책 P를 지나쳐 이동할 때 이동 후 누가 먼저 평가되는지로 판정한다.
- 허용↓(거부를 지나 아래로): 허용 트래픽이 거부에 막힘 → '차단 정책에 걸림'
- 거부↑(허용을 지나 위로): 허용 정책의 트래픽이 막힘 → 'Shadow됨'
- 허용↑(거부를 지나 위로) / 거부↓(허용을 지나 아래로): 막히던 트래픽이 새로 허용됨 → '차단 해제됨'
"""
from itertools import count
from types import SimpleNamespace as NS

import pytest

from app.services.analysis.impact import ImpactAnalyzer
from app.services.policy_builder.member_resolver import compute_policy_member_rows

_ids = count(1)


def _policy(pid, action, src="10.0.0.1", dst="10.0.0.2", svc="tcp/22"):
    addr, svc_rows = compute_policy_member_rows(src, dst, svc, {}, {})
    return NS(
        id=pid, seq=pid, rule_name=f"r{pid}", action=action, application="any",
        address_members=[NS(**{"id": next(_ids), "token": None, **r}) for r in addr],
        service_members=[NS(**{"id": next(_ids), **r}) for r in svc_rows],
    )


def _analyze(policies, target_index, new_position, direction):
    analyzer = ImpactAnalyzer(None, NS(device_id=1), [policies[target_index].id], move_direction=direction)
    analyzer.new_position = new_position
    result = analyzer._analyze_single_policy(policies[target_index], target_index, policies)
    return [(r["policy_id"], r["impact_type"]) for r in result["blocking_policies"] + result["shadowed_policies"]], result


def test_allow_moved_down_past_deny_is_blocked():
    policies = [_policy(1, "allow"), _policy(2, "deny"), _policy(3, "allow", dst="10.9.9.9")]
    impacts, result = _analyze(policies, 0, 2, "below")
    assert impacts == [(2, "차단 정책에 걸림")]
    assert result["move_feasibility"] == "blocked"


def test_deny_moved_up_past_allow_shadows_it():
    policies = [_policy(1, "allow", dst="10.9.9.9"), _policy(2, "allow"), _policy(3, "deny")]
    impacts, _ = _analyze(policies, 2, 1, "above")
    assert impacts == [(2, "Shadow됨")]


def test_allow_moved_up_past_deny_unblocks_traffic():
    policies = [_policy(1, "allow", dst="10.9.9.9"), _policy(2, "deny"), _policy(3, "allow")]
    impacts, result = _analyze(policies, 2, 1, "above")
    assert impacts == [(2, "차단 해제됨")]
    assert "허용" in result["blocking_policies"][0]["reason"] or "허용" in result["shadowed_policies"][0]["reason"]
    assert result["move_feasibility"] == "blocked"


def test_deny_moved_down_past_allow_unblocks_traffic():
    policies = [_policy(1, "deny"), _policy(2, "allow"), _policy(3, "allow", dst="10.9.9.9")]
    impacts, _ = _analyze(policies, 0, 2, "below")
    assert impacts == [(2, "차단 해제됨")]


@pytest.mark.parametrize("target_action, other_action, start, new_pos, direction", [
    ("allow", "allow", 0, 2, "below"),   # 같은 허용끼리 아래로 — 동작 변화 없음
    ("deny", "deny", 0, 2, "below"),
    ("deny", "deny", 2, 1, "above"),
])
def test_same_action_moves_without_effect(target_action, other_action, start, new_pos, direction):
    policies = [_policy(1, "allow", dst="10.9.9.9"), _policy(2, other_action), _policy(3, "allow", dst="10.9.9.9")]
    policies[start] = _policy(policies[start].id, target_action)
    impacts, result = _analyze(policies, start, new_pos, direction)
    assert impacts == []
    assert result["move_feasibility"] == "full"
