"""편집모드 반영 속도 — 그리드 순서 계산은 멤버를 읽지 않고, 붙여넣은 정책은 한 번에 순서대로 저장한다."""
import asyncio

from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.crud import crud_pending_policy_change
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.schemas.pending_policy_change import PendingPolicyChangeCreate
from app.services.policy_builder.insertion_analyzer import build_full_order


def _with_db(body):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(id=1, name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                db.add_all([Policy(id=i, device_id=1, seq=i, rule_name=f"r{i}", action="allow", source="any",
                                   destination="any", service="any", application="any", is_active=True, enable=True)
                            for i in range(1, 4)])
                await db.commit()
                return await body(db, engine)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_build_full_order_does_not_query_members():
    async def body(db, engine):
        statements = []
        event.listen(engine.sync_engine, "before_cursor_execute",
                     lambda conn, cursor, stmt, *a: statements.append(stmt))
        items = await build_full_order(db, 1)
        assert [it["rule_name"] for it in items] == ["r1", "r2", "r3"]
        assert not any("policy_address_members" in s or "policy_service_members" in s for s in statements)
    _with_db(body)


def test_create_many_keeps_order_in_one_commit():
    async def body(db, engine):
        commits = []
        event.listen(engine.sync_engine, "commit", lambda conn: commits.append(1))
        reqs = [PendingPolicyChangeCreate(change_type="create", client_key=f"draft-{i}",
                                          payload={"rule_name": f"new{i}"}) for i in range(30)]
        created = await crud_pending_policy_change.create_many(db, 1, reqs, user_id=None)
        assert len(commits) == 1
        assert [c.payload["rule_name"] for c in created] == [f"new{i}" for i in range(30)]
        ids = [c.id for c in created]
        assert ids == sorted(ids)
    _with_db(body)
