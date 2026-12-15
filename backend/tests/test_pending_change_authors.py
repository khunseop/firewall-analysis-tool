"""편집모드 변경 계획은 장비 단위로 쌓여 여러 사람의 변경이 섞인다.
누가 만든 변경인지 보여 주고, '내 변경만' 취소·CLI 생성할 수 있어야 한다."""
import asyncio
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import crud, schemas
from app.api.api_v1.endpoints import policy_builder as ep
from app.db.session import Base
from app.models.device import Device
from app.models.user import User


def _with_db(fn):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                me, other = User(username="kim", hashed_password="x"), User(username="lee", hashed_password="x")
                db.add_all([me, other])
                await db.commit()
                for user, key in ((me, "a"), (other, "b"), (other, "c")):
                    await crud.pending_policy_change.create(
                        db, 1, schemas.PendingPolicyChangeCreate(change_type="delete", client_key=key, payload={}), user.id)
                return await fn(db, me, other)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_list_shows_author_and_whether_it_is_mine():
    async def fn(db, me, other):
        rows = await ep.list_pending_changes(1, db, me)
        return [(r.created_by_username, r.is_mine) for r in rows]
    assert _with_db(fn) == [("kim", True), ("lee", False), ("lee", False)]


def test_clear_only_mine_keeps_other_users_changes():
    async def fn(db, me, other):
        await ep.clear_pending_changes(1, only_mine=True, db=db, current_user=me)
        return [c.created_by_user_id for c in await crud.pending_policy_change.get_by_device(db, 1)]
    assert _with_db(fn) == [2, 2]


def test_clear_everyone_removes_other_users_changes_too():
    """장비 작업이 끝난 뒤 '다른 사람 것까지 전체 취소'는 작성자와 관계없이 모두 지운다."""
    async def fn(db, me, other):
        await ep.clear_pending_changes(1, only_mine=False, db=db, current_user=me)
        return await crud.pending_policy_change.get_by_device(db, 1)
    assert _with_db(fn) == []


def _plan(monkeypatch, request, user_id):
    policies = [SimpleNamespace(id=1, rule_name="r1", vsys=None), SimpleNamespace(id=2, rule_name="r2", vsys=None)]
    changes = [
        SimpleNamespace(id=10, change_type="delete", target_policy_id=1, payload={}, created_at=None, created_by_user_id=1),
        SimpleNamespace(id=11, change_type="delete", target_policy_id=2, payload={}, created_at=None, created_by_user_id=2),
    ]

    async def fake_device(db, device_id):
        return SimpleNamespace(id=device_id, vendor="paloalto", multi_vsys="off")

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

    async def fake_names(db, ids):
        return {1: "kim", 2: "lee"}

    monkeypatch.setattr(ep, "_get_palo_alto_device", fake_device)
    monkeypatch.setattr(ep.crud.pending_policy_change, "get_by_device", fake_changes)
    monkeypatch.setattr(ep.crud.policy, "get_all_active_policies_by_device", fake_active)
    monkeypatch.setattr(ep.crud.policy, "get_policy", fake_get_policy)
    monkeypatch.setattr(ep.object_gap, "find_missing_objects", fake_missing)
    monkeypatch.setattr(ep, "_load_defaults", fake_defaults)
    monkeypatch.setattr(ep, "_usernames", fake_names)
    return asyncio.run(ep.plan_bulk_policy(1, request, None, SimpleNamespace(id=user_id)))


def test_plan_includes_everyone_by_default_and_reports_authors(monkeypatch):
    r = _plan(monkeypatch, schemas.BulkPolicyPlanRequest(), 1)
    assert len(r.delete_commands) == 2
    assert [(a.username, a.count, a.is_me) for a in r.authors] == [("kim", 1, True), ("lee", 1, False)]


def test_plan_only_mine_excludes_other_users_changes(monkeypatch):
    r = _plan(monkeypatch, schemas.BulkPolicyPlanRequest(only_mine=True), 1)
    assert [c.command for c in r.delete_commands] == ["delete rulebase security rules r1"]


def test_pending_summary_counts_mine_and_others_per_device():
    async def fn(db, me, other):
        # 신규 오브젝트는 정책 변경을 따라오는 부속이라 세지 않는다
        await crud.pending_policy_change.create(
            db, 1, schemas.PendingPolicyChangeCreate(change_type="new_object", client_key="o", payload={"name": "h"}), me.id)
        rows = await ep.pending_summary(db, me)
        return [(r.device_id, r.device_name, r.mine, r.others) for r in rows]
    assert _with_db(fn) == [(1, "FW", 1, 2)]
