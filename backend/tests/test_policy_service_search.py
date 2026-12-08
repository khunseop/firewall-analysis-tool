"""서비스 검색에서 프로토콜을 붙이면(tcp/443) 서비스가 any인 정책을 놓치던 버그 회귀 테스트."""
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.crud.crud_policy import _svc_policy_ids
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.models.policy_members import PolicyServiceMember

# policy_id: (protocol, port_start, port_end)
MEMBERS = {
    1: ("tcp", 443, 443),
    2: ("any", 0, 65535),
    3: ("udp", 443, 443),
    4: ("tcp", 80, 80),
}


def _search(tokens):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                for pid, (proto, start, end) in MEMBERS.items():
                    db.add(Policy(id=pid, device_id=1, rule_name=f"r{pid}", source="any", destination="any",
                                  service="x", action="allow", vsys="vsys1"))
                    db.add(PolicyServiceMember(device_id=1, policy_id=pid, token="x", token_type="proto_port",
                                               protocol=proto, port_start=start, port_end=end))
                await db.commit()
                return await _svc_policy_ids(db, [1], tokens)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_protocol_search_includes_any_service_policies():
    assert _search(["tcp/443"]) == {1, 2}


def test_portless_protocol_search_unchanged():
    assert _search(["443"]) == {1, 2, 3}
