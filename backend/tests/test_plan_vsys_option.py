"""CLI 생성(/plan)의 vsys 포함 여부: 기본은 장비 multi-vsys 값, 요청으로 덮어쓸 수 있다.
기존 정책 변경은 그 정책의 vsys, 신규 오브젝트는 선택한 vsys를 쓴다."""
import asyncio
from types import SimpleNamespace

from app import schemas
from app.api.api_v1.endpoints import policy_builder as ep


def _run(monkeypatch, multi_vsys, request):
    policies = [SimpleNamespace(id=1, rule_name="r1", vsys="vsys2"), SimpleNamespace(id=2, rule_name="r2", vsys="vsys1")]
    changes = [
        SimpleNamespace(id=10, change_type="delete", target_policy_id=1, payload={}, created_at=None, created_by_user_id=None),
        SimpleNamespace(id=11, change_type="new_object", target_policy_id=None, created_at=None, created_by_user_id=None,
                        payload={"object_kind": "address", "name": "h1", "ip_address": "10.0.0.1"}),
    ]

    async def fake_device(db, device_id):
        return SimpleNamespace(id=device_id, vendor="paloalto", multi_vsys=multi_vsys)

    async def fake_changes(db, device_id):
        return changes

    async def fake_active(db, device_id):
        return policies

    async def fake_get_policy(db, policy_id):
        return next(p for p in policies if p.id == policy_id)

    async def fake_missing(db, device_id, rows):
        return []

    async def fake_defaults(db):
        return {}

    monkeypatch.setattr(ep, "_get_palo_alto_device", fake_device)
    monkeypatch.setattr(ep.crud.pending_policy_change, "get_by_device", fake_changes)
    monkeypatch.setattr(ep.crud.policy, "get_all_active_policies_by_device", fake_active)
    monkeypatch.setattr(ep.crud.policy, "get_policy", fake_get_policy)
    monkeypatch.setattr(ep.object_gap, "find_missing_objects", fake_missing)
    monkeypatch.setattr(ep, "_load_defaults", fake_defaults)
    return asyncio.run(ep.plan_bulk_policy(1, request, None, SimpleNamespace(id=1)))


def test_multi_vsys_on_uses_policy_vsys_and_selected_vsys(monkeypatch):
    r = _run(monkeypatch, "on", schemas.BulkPolicyPlanRequest())
    assert r.include_vsys is True and r.vsys == "vsys1" and r.available_vsys == ["vsys1", "vsys2"]
    assert r.delete_commands[0].command == "delete vsys vsys2 rulebase security rules r1"
    assert r.object_commands[0].command.startswith("set vsys vsys1 address h1")


def test_multi_vsys_off_omits_vsys(monkeypatch):
    r = _run(monkeypatch, "off", schemas.BulkPolicyPlanRequest())
    assert r.include_vsys is False
    assert r.delete_commands[0].command == "delete rulebase security rules r1"
    assert r.object_commands[0].command.startswith("set address h1")


def test_request_overrides_device_value(monkeypatch):
    r = _run(monkeypatch, None, schemas.BulkPolicyPlanRequest(include_vsys=True, vsys="vsys2"))
    assert r.include_vsys is True and r.vsys == "vsys2"
    assert r.object_commands[0].command.startswith("set vsys vsys2 address h1")
