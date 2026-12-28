"""NGF 편집모드: 변경 계획 → 정책 배치파일 후보 + 작업 목록."""
import asyncio
import io
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints import policy_builder as ep
from app.db.session import Base
from app.models.device import Device
from app.models.network_object import NetworkObject
from app.models.pending_policy_change import PendingPolicyChange
from app.models.policy import Policy
from app.services.policy_builder.ngf_export import create_candidates, worklist_rows

ME = SimpleNamespace(id=1, username="kim")


def _chg(id, type, payload, target=None, key=None, user=1):
    return SimpleNamespace(id=id, change_type=type, payload=payload, target_policy_id=target,
                           client_key=key or f"draft-{id}-1000", created_by_user_id=user)


ROW = {"rule_name": "new_web", "rule_action": "allow", "disabled": False, "from_zone": "INT", "source": "10.1.1.1",
       "source_user": "any", "to_zone": "EXT", "destination": "20.1.1.0/24", "service": "tcp/443",
       "application": "any", "description": "d", "log_end": "", "log_setting": ""}


def test_create_candidates_maps_fields():
    cands = create_candidates([_chg(1, "create", {**ROW, "position": "before", "reference_policy_id": 5})])
    assert cands == [{"name": "new_web", "action": "allow", "disabled": False, "from_zone": "INT", "to_zone": "EXT",
                      "sources": ["10.1.1.1"], "destinations": ["20.1.1.0/24"], "services": ["tcp/443"]}]


def test_worklist_rows_order_and_text():
    pols = {5: SimpleNamespace(rule_name="web", rule_id="1001"), 6: SimpleNamespace(rule_name="db", rule_id="1002"),
            7: SimpleNamespace(rule_name="app", rule_id=None)}
    changes = [
        _chg(1, "create", {**ROW, "position": "before", "reference_policy_id": 5}),
        _chg(2, "delete", {}, target=6),
        _chg(3, "modify", {"source": {"added": ["10.9.9.9"], "removed": ["old"]}}, target=7, key="bulk-modify-1000-0"),
        _chg(4, "disable", {"disabled": True}, target=5),
        _chg(5, "move", {"position": "after", "reference_policy_id": 6}, target=7, key="move-7-1000"),
        _chg(6, "create", {**ROW, "rule_name": "bottom", "position": "bottom", "reference_policy_id": None}),
    ]
    rows = worklist_rows(changes, pols)
    assert [r[1] for r in rows] == ["새 정책 위치", "새 정책 위치", "수정", "비활성화", "삭제", "이동"]
    assert rows[0][2] == "new_web" and "web (ID 1001) 앞" in rows[0][3]
    assert "맨 아래" in rows[1][3]
    assert rows[2][2] == "app" and "출발지 추가: 10.9.9.9" in rows[2][3] and "출발지 삭제: old" in rows[2][3]
    assert rows[5][2] == "app" and "db (ID 1002) 뒤" in rows[5][3]
    assert [r[0] for r in rows] == [1, 2, 3, 4, 5, 6]


# ── 엔드포인트 ─────────────────────────────

def _run(scenario):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(id=1, name="NGF1", ip_address="10.0.0.1", vendor="ngf", username="u", password="p"))
                db.add(Device(id=2, name="PA1", ip_address="10.0.0.2", vendor="paloalto", username="u", password="p"))
                await db.flush()
                db.add(Policy(id=5, device_id=1, seq=1, rule_name="1001", action="allow", source="a",
                              destination="b", service="c", is_active=True))
                db.add(NetworkObject(device_id=1, name="web01", ip_address="10.1.1.1", zone="INT",
                                     ip_version=4, ip_start=167837953, ip_end=167837953))
                await db.commit()
                return await scenario(db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


async def _add(db, type, payload, target=None, key="draft-1-1000"):
    db.add(PendingPolicyChange(device_id=1, change_type=type, payload=payload, target_policy_id=target,
                               client_key=key, created_by_user_id=1))
    await db.commit()


def test_ngf_pending_changes_allowed_and_plan_still_paloalto_only():
    async def scenario(db):
        await ep.list_pending_changes(1, db, ME)
        with pytest.raises(HTTPException) as e:
            await ep.verify_against_device(1, db, ME)
        return e.value.status_code

    assert _run(scenario) == 400


def test_ngf_batch_check_and_downloads():
    async def scenario(db):
        await _add(db, "create", {**ROW, "position": "before", "reference_policy_id": 5})
        await _add(db, "delete", {}, target=5, key="del-5")
        check = await ep.ngf_batch_check(1, db=db, current_user=ME)
        pol = await ep.ngf_batch_policies(1, comment="CHG-1", db=db, current_user=ME)
        work = await ep.ngf_batch_worklist(1, db=db, current_user=ME)
        return check, pol, work

    check, pol, work = _run(scenario)
    assert check["create_count"] == 1 and check["manual_count"] == 2 and check["errors"] == []
    rows = [[c.value for c in r] for r in load_workbook(io.BytesIO(pol.body)).active.iter_rows()]
    assert "web01" in rows[2] and "CHG-1" in rows[2]
    wrows = [[c.value for c in r] for r in load_workbook(io.BytesIO(work.body)).active.iter_rows()]
    assert wrows[0] == ["순번", "작업", "정책", "내용"] and len(wrows) == 3


def test_ngf_batch_unknown_object_blocks_policy_download():
    async def scenario(db):
        await _add(db, "create", {**ROW, "source": "nope_obj"})
        check = await ep.ngf_batch_check(1, db=db, current_user=ME)
        with pytest.raises(HTTPException) as e:
            await ep.ngf_batch_policies(1, db=db, current_user=ME)
        return check, e.value.status_code

    check, code = _run(scenario)
    assert any("nope_obj" in x for x in check["errors"]) and code == 409


def test_ngf_batch_rejects_paloalto():
    async def scenario(db):
        with pytest.raises(HTTPException) as e:
            await ep.ngf_batch_check(2, db=db, current_user=ME)
        return e.value.status_code

    assert _run(scenario) == 400
