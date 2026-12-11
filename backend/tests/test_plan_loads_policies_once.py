"""CLI 생성(/plan)이 이동 건수만큼 장비 전체 정책을 다시 읽지 않는다.

정책 수만 건 장비에서 이동 수십 건이면 멤버까지 매번 다시 읽느라 수 분씩 걸리고,
그동안 이벤트 루프가 막혀 다른 요청도 멈췄다.
"""
import asyncio
from types import SimpleNamespace

from app import schemas
from app.api.api_v1.endpoints import policy_builder as ep
from app.services.policy_builder import insertion_analyzer as ia


def _policy(pid):
    return SimpleNamespace(
        id=pid, rule_name=f"r{pid}", vsys=None, action="allow", seq=pid, enable=True,
        source="any", destination="any", service="any", application="any",
        address_members=[], service_members=[],
    )


def test_plan_with_many_moves_loads_policies_once(monkeypatch):
    policies = [_policy(i) for i in range(1, 51)]
    moves = [
        SimpleNamespace(id=100 + i, change_type="move", target_policy_id=i, client_key=f"k-1-{i}",
                        payload={"position": "top"}, created_at=None, created_by_user_id=None)
        for i in range(1, 21)
    ]
    loads = {"n": 0}

    async def fake_load(db, device_id):
        loads["n"] += 1
        return policies

    async def fake_device(db, device_id):
        return SimpleNamespace(id=device_id, vendor="paloalto", multi_vsys=None)

    async def fake_changes(db, device_id):
        return moves

    async def fake_active(db, device_id):
        return policies

    async def fake_missing(db, device_id, rows):
        return []

    async def fake_defaults(db):
        return {}

    async def fake_ref(db, ref_id):
        return None

    monkeypatch.setattr(ep, "load_policies_for_builder", fake_load)
    monkeypatch.setattr(ia, "load_policies_for_builder", fake_load)
    monkeypatch.setattr(ep, "_get_palo_alto_device", fake_device)
    monkeypatch.setattr(ep.crud.pending_policy_change, "get_by_device", fake_changes)
    monkeypatch.setattr(ep.crud.policy, "get_all_active_policies_by_device", fake_active)
    monkeypatch.setattr(ep.object_gap, "find_missing_objects", fake_missing)
    monkeypatch.setattr(ep, "_load_defaults", fake_defaults)
    monkeypatch.setattr(ep, "_reference_rule_name", fake_ref)
    monkeypatch.setattr(ia, "_find_conflicts", lambda real, virtual, index: [])

    result = asyncio.run(ep.plan_bulk_policy(1, schemas.BulkPolicyPlanRequest(), None, SimpleNamespace(id=1)))

    assert len(result.move_commands) == 20
    assert loads["n"] == 1
