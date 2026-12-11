"""중복 객체 분석: 값은 같은데 이름만 다른 객체를 묶는다."""
import asyncio
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.device import Device
from app.models.network_group import NetworkGroup
from app.models.network_object import NetworkObject
from app.models.policy import Policy
from app.models.service import Service
from app.models.service_group import ServiceGroup
from app.services.analysis.duplicate_objects import DuplicateObjectsAnalyzer


def _analyze(rows):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(id=1, name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                db.add_all(rows)
                await db.commit()
                return await DuplicateObjectsAnalyzer(db, SimpleNamespace(id=1, device_id=1)).analyze()
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_groups_same_value_objects_with_usage():
    res = _analyze([
        NetworkObject(device_id=1, name="web1", ip_address="10.1.1.1", ip_start=167837953, ip_end=167837953),
        NetworkObject(device_id=1, name="H_10.1.1.1", ip_address="10.1.1.1/32", ip_start=167837953, ip_end=167837953),
        NetworkObject(device_id=1, name="other", ip_address="10.1.1.2", ip_start=167837954, ip_end=167837954),
        NetworkObject(device_id=1, name="gone", ip_address="10.1.1.1", ip_start=167837953, ip_end=167837953,
                      is_active=False),
        Service(device_id=1, name="https", protocol="tcp", port="443", port_start=443, port_end=443),
        Service(device_id=1, name="TCP_443", protocol="TCP", port="443", port_start=443, port_end=443),
        Service(device_id=1, name="udp443", protocol="udp", port="443", port_start=443, port_end=443),
        NetworkGroup(device_id=1, name="g1", members="web1,other"),
        NetworkGroup(device_id=1, name="g2", members="other, web1"),
        ServiceGroup(device_id=1, name="sg", members="https"),
        Policy(device_id=1, rule_name="r1", action="allow", source="web1", destination="g1", service="https",
               is_active=True),
        Policy(device_id=1, rule_name="r2", action="allow", source="web1", destination="any", service="any",
               is_active=True),
    ])
    by_kind = {}
    for r in res:
        by_kind.setdefault(r["kind"], {}).setdefault(r["set_number"], []).append(r)
    addr = list(by_kind["주소 객체"].values())
    assert len(addr) == 1 and {r["name"] for r in addr[0]} == {"web1", "H_10.1.1.1"}
    assert {r["name"]: r["policy_refs"] for r in addr[0]} == {"web1": 2, "H_10.1.1.1": 0}
    svc = list(by_kind["서비스 객체"].values())
    assert len(svc) == 1 and {r["name"] for r in svc[0]} == {"https", "TCP_443"}
    grp = list(by_kind["주소 그룹"].values())
    assert len(grp) == 1 and {r["name"] for r in grp[0]} == {"g1", "g2"}
    assert "서비스 그룹" not in by_kind
    # 세트 번호는 결과 전체에서 겹치지 않는다
    assert len({r["set_number"] for r in res}) == 3


def test_no_duplicates_no_rows():
    assert _analyze([NetworkObject(device_id=1, name="a", ip_address="1.1.1.1", ip_start=1, ip_end=1)]) == []
