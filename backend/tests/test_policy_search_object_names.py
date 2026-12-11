"""정책 검색 응답의 valid_object_names(상세 창에서 눌러 볼 수 있는 객체 이름).

예전에는 선택한 장비의 객체를 전부 읽어 이름을 모두 보냈다. 장비 60대·객체 12만 개면
검색 시간의 85%가 여기에 들고 결과 120건짜리 응답도 1.4MB가 됐다.
이제는 결과 정책이 실제로 쓰는 이름 중 객체로 존재하는 것만 돌려준다."""
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints.firewall_query import referenced_object_names
from app.db.session import Base
from app.models.device import Device
from app.models.network_group import NetworkGroup
from app.models.network_object import NetworkObject
from app.models.policy import Policy
from app.models.service import Service
from app.models.service_group import ServiceGroup


def _run(policies_kw):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add_all([
                    Device(id=1, name="A", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"),
                    Device(id=2, name="B", ip_address="10.0.0.2", vendor="paloalto", username="u", password="p"),
                ])
                await db.flush()
                db.add_all([
                    NetworkObject(device_id=1, name="web", ip_address="1.1.1.1"),
                    NetworkObject(device_id=1, name="unused", ip_address="1.1.1.2"),
                    NetworkObject(device_id=1, name="gone", ip_address="1.1.1.3", is_active=False),
                    NetworkObject(device_id=2, name="other_dev", ip_address="1.1.1.4"),
                    NetworkGroup(device_id=1, name="grp", members="web"),
                    Service(device_id=1, name="svc-https", protocol="tcp", port="443"),
                    ServiceGroup(device_id=1, name="svc-grp", members="svc-https"),
                ])
                policies = [Policy(device_id=1, rule_name=f"r{i}", action="allow", **kw)
                            for i, kw in enumerate(policies_kw)]
                db.add_all(policies)
                await db.commit()
                return await referenced_object_names(db, [1], policies)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_only_names_used_by_result_policies_and_existing():
    names = _run([
        dict(source="web, grp", destination="10.0.0.0/8,gone", service="svc-https,svc-grp,tcp-80"),
    ])
    assert names == {"web", "grp", "svc-https", "svc-grp"}


def test_unused_and_other_device_objects_excluded():
    names = _run([dict(source="any", destination="other_dev", service="any")])
    assert names == set()


def test_no_policies_no_query():
    assert _run([]) == set()
