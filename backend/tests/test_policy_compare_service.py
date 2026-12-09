"""정책 비교 서비스 — 기존 정책·대기 신규/수정 정책을 같은 방식(그룹 재귀 해석)으로 풀어 비교한다."""
import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.device import Device
from app.models.network_group import NetworkGroup
from app.models.network_object import NetworkObject
from app.models.pending_policy_change import PendingPolicyChange
from app.models.policy import Policy
from app.models.service import Service
from app.models.service_group import ServiceGroup
from app.services.policy_compare import compare_policies

A, B1 = 1, 2


def _run(a_id, b_ids, extra_changes=(), defaults=None, apply_pending=True):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(id=1, name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                db.add_all([
                    NetworkObject(device_id=1, name="h1", ip_address="10.1.1.5", is_active=True),
                    NetworkObject(device_id=1, name="h2", ip_address="10.1.1.6", is_active=True),
                    NetworkObject(device_id=1, name="web.example.com", ip_address="web.example.com", type="fqdn", is_active=True),
                    NetworkGroup(device_id=1, name="g", members="h1,h2", is_active=True),
                    Service(device_id=1, name="tcp-443", protocol="tcp", port="443", is_active=True),
                    Policy(id=A, device_id=1, seq=1, rule_name="A-wide", action="allow", source="g",
                           destination="any", service="tcp-443", application="any", is_active=True, enable=True),
                    Policy(id=B1, device_id=1, seq=2, rule_name="B-narrow", action="allow", source="h1",
                           destination="web.example.com", service="tcp-443", application="any", is_active=True, enable=True),
                    PendingPolicyChange(id=7, device_id=1, change_type="new_object", client_key="k",
                                        payload={"name": "h3", "object_kind": "address", "ip_address": "10.9.9.9"}),
                    PendingPolicyChange(id=8, device_id=1, change_type="create", client_key="k",
                                        payload={"rule_name": "B-new", "rule_action": "allow", "source": "h3",
                                                 "destination": "any", "service": "tcp-443", "application": "any",
                                                 "position": "bottom"}),
                    *extra_changes,
                ])
                await db.commit()
                return await compare_policies(db, 1, a_id=a_id, b_ids=b_ids, defaults=defaults, apply_pending=apply_pending)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def _field(result, name):
    return next(f for f in result["fields"] if f["field"] == name)


def test_existing_and_pending_policies_compared_by_name_and_range():
    r = _run(A, [B1, -8])
    assert r["a"]["rule_name"] == "A-wide"
    assert [b["rule_name"] for b in r["b"]] == ["B-narrow", "B-new"]
    src = _field(r, "source")
    assert src["names"]["only_a"] == ["g"]
    assert {x["value"] for x in src["names"]["only_b"]} == {"h1", "h3"}
    assert src["ranges"]["common"] == [{"value": "10.1.1.5", "sources": [B1]}]
    assert src["ranges"]["only_a"] == ["10.1.1.6"]
    assert src["ranges"]["only_b"] == [{"value": "10.9.9.9", "sources": [-8]}]
    assert src["same"] is False


def test_identical_field_is_same():
    r = _run(A, [B1, -8])
    svc = _field(r, "service")
    assert svc["same"] is True
    assert svc["ranges"]["common"] == [{"value": "tcp/443", "sources": [B1, -8]}]
    assert _field(r, "action")["same"] is True


def test_any_vs_unresolvable_destination():
    r = _run(A, [B1])
    dst = _field(r, "destination")
    assert dst["ranges"]["only_a"] == ["any"]
    assert dst["ranges"]["unresolved_b"] == [{"value": "web.example.com", "sources": [B1]}]
    assert dst["same"] is False


def test_pending_modify_is_applied():
    modify = PendingPolicyChange(id=9, device_id=1, change_type="modify", target_policy_id=B1, client_key="k",
                                 payload={"source": {"added": ["h2"], "removed": []}})
    src = _field(_run(A, [B1], [modify]), "source")
    assert src["ranges"]["common"] == [{"value": "10.1.1.5-10.1.1.6", "sources": [B1]}]
    assert src["ranges"]["only_a"] == []


def test_unknown_id_and_a_in_b_rejected():
    with pytest.raises(ValueError):
        _run(A, [999])
    with pytest.raises(ValueError):
        _run(A, [A])


def test_request_limits_b_count():
    from pydantic import ValidationError
    from app.schemas import PolicyCompareRequest
    with pytest.raises(ValidationError):
        PolicyCompareRequest(a_id=1, b_ids=[])
    with pytest.raises(ValidationError):
        PolicyCompareRequest(a_id=1, b_ids=list(range(2, 53)))


def test_result_fits_response_schema():
    from app.schemas import PolicyCompareResult
    PolicyCompareResult.model_validate(_run(A, [B1, -8]))


def test_blank_fields_of_pending_new_policy_use_cli_defaults():
    # 신규 정책의 빈 필드는 CLI 생성 때 Settings 기본값으로 채워진다 — 비교도 같은 값으로 해야 한다.
    r = _run(A, [-8], defaults={"source_user": "any", "from_zone": "trust"})
    user = _field(r, "user")
    assert user["names"]["only_b"] == [{"value": "any", "sources": [-8]}]
    assert _field(r, "from_zone")["names"]["only_b"] == [{"value": "trust", "sources": [-8]}]


def test_unresolvable_member_inside_service_group_is_reported():
    # 포트 없는 서비스(ICMP 등)가 그룹 안에 있으면 범위 비교에서 빠지되 '범위 계산 불가'로 남아야 한다.
    extra = [
        Service(device_id=1, name="ping", protocol=None, port=None, is_active=True),
        ServiceGroup(device_id=1, name="G", members="tcp-443,ping", is_active=True),
        Policy(id=3, device_id=1, seq=3, rule_name="C", action="allow", source="h1", destination="any",
               service="G", application="any", is_active=True, enable=True),
    ]
    svc = _field(_run(3, [B1], extra), "service")
    assert svc["ranges"]["common"] == [{"value": "tcp/443", "sources": [B1]}]
    assert svc["ranges"]["unresolved_a"] == ["ping"]


def test_without_pending_uses_device_state():
    # 일반 모드: 화면(장비 기준 값)과 같게 대기 수정은 반영하지 않고, 대기 신규 정책은 고를 수 없다.
    modify = PendingPolicyChange(id=9, device_id=1, change_type="modify", target_policy_id=B1, client_key="k",
                                 payload={"source": {"added": ["h2"], "removed": []}})
    src = _field(_run(A, [B1], [modify], apply_pending=False), "source")
    assert src["ranges"]["common"] == [{"value": "10.1.1.5", "sources": [B1]}]
    with pytest.raises(ValueError):
        _run(A, [-8], apply_pending=False)


def test_unresolved_address_shows_object_name_with_value():
    # FQDN 객체는 값만 보이면 어느 객체인지 알 수 없다 — '객체명 (값)'으로 보여준다.
    extra = [
        NetworkObject(device_id=1, name="web-fqdn", ip_address="www.example.com", type="fqdn", is_active=True),
        Policy(id=3, device_id=1, seq=3, rule_name="C", action="allow", source="h1", destination="web-fqdn",
               service="tcp-443", application="any", is_active=True, enable=True),
    ]
    dst = _field(_run(3, [B1], extra), "destination")
    assert dst["ranges"]["unresolved_a"] == ["web-fqdn (www.example.com)"]
    # 이름과 값이 같으면 한 번만
    assert dst["ranges"]["unresolved_b"] == [{"value": "web.example.com", "sources": [B1]}]
