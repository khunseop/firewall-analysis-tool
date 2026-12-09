"""서비스·IP 조건에 맞는 정책이 아주 많을 때(예: 장비 125대에서 8080 — any 서비스·넓은 포트 범위가 모두 걸림)
맞는 정책 ID를 전부 바인딩 변수(?)로 최종 쿼리에 넣어 SQLite 변수 한도(32,766)를 넘겨 검색이 실패하던 문제."""
import asyncio
import sqlite3

from sqlalchemy import event, insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import schemas
from app.crud.crud_policy import search_policies
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.models.policy_members import PolicyAddressMember, PolicyServiceMember

N = 40_000          # SQLite 바인딩 변수 한도(32,766)보다 많이
DENY_EVERY = 4      # 4개 중 1개는 deny


def _search(expr):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")

        # 이 PC의 SQLite는 변수 한도가 25만이라 재현되지 않는다 — Windows 파이썬 기본값(32,766)으로 낮춘다
        @event.listens_for(engine.sync_engine, "connect")
        def _limit(dbapi_conn, _):
            conn = dbapi_conn.driver_connection  # aiosqlite — sqlite3 연결은 자기 스레드에서만 다룰 수 있다
            dbapi_conn.await_(conn._execute(conn._conn.setlimit, sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 32_766))

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                await db.execute(insert(Policy), [
                    dict(id=i, device_id=1, rule_name=f"r{i}", source="any", destination="x", service="any",
                         action="deny" if i % DENY_EVERY == 0 else "allow", is_active=True, seq=i)
                    for i in range(1, N + 1)
                ])
                await db.execute(insert(PolicyServiceMember), [
                    dict(device_id=1, policy_id=i, token="any", token_type="proto_port", protocol="any",
                         port_start=0, port_end=65535)
                    for i in range(1, N + 1)
                ])
                await db.execute(insert(PolicyAddressMember), [
                    dict(device_id=1, policy_id=i, direction="destination", token_type="ipv4_range",
                         ip_start=0, ip_end=2 ** 32 - 1)
                    for i in range(1, N + 1)
                ])
                await db.commit()
                req = schemas.PolicySearchRequest(device_ids=[1], filter_expression=expr)
                return [p.id for p in await search_policies(db, req)]
        finally:
            await engine.dispose()
    return asyncio.run(main())


def L(field, operator, value="", negate=False):
    return {"type": "LEAF", "field": field, "operator": operator, "value": value, "negate": negate}


def test_service_port_matching_more_policies_than_sqlite_variable_limit():
    assert len(_search(L("service", "overlaps", "8080"))) == N


def test_service_dst_ip_and_action_combined():
    ids = _search({"type": "AND", "children": [
        L("service", "overlaps", "8080"), L("dst_ip", "overlaps", "10.0.0.1,10.0.0.2"), L("action", "equals", "deny"),
    ]})
    assert len(ids) == N // DENY_EVERY and ids == sorted(ids)


def test_negated_service_with_many_matches():
    assert _search(L("service", "overlaps", "8080", negate=True)) == []
