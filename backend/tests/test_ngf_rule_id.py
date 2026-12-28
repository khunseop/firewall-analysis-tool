"""NGF 정책명(name)·정책 ID(fw_rule_id) 분리 파싱과, 정책 ID 기준 동기화 회귀 테스트."""
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import schemas
from app.db.session import Base
from app.models.change_log import ChangeLog
from app.models.device import Device
from app.models.policy import Policy
from app.services.firewall.vendors.ngf import NGFClient
from app.services.sync import tasks


def test_export_security_rules_reads_name_and_rule_id(monkeypatch):
    client = NGFClient("h", "u", "p")
    monkeypatch.setattr(client, "login", lambda: "tok")
    monkeypatch.setattr(client, "logout", lambda: True)
    monkeypatch.setattr(client, "get_fw4_rules", lambda: {"result": [
        {"seq": 1, "fw_rule_id": 1001, "name": "web_allow", "use": 1, "action": 1},
        {"seq": 2, "fw_rule_id": 1002, "name": "", "use": 1, "action": 1},
        {"seq": 3, "fw_rule_id": 9999, "name": "default", "use": 1, "action": 0},
    ]})
    df = client.export_security_rules()
    assert df[["rule_name", "rule_id"]].to_dict(orient="records") == [
        {"rule_name": "web_allow", "rule_id": "1001"}, {"rule_name": "1002", "rule_id": "1002"}]


def _incoming(**kw):
    data = dict(device_id=1, source="any", destination="any", service="any", action="allow", seq=1, enable=True)
    data.update(kw)
    return schemas.PolicyCreate(**data)


def _run(existing: list[dict], incoming: list):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        original = tasks.SessionLocal
        tasks.SessionLocal = maker
        try:
            async with maker() as db:
                db.add(Device(name="NGF", ip_address="10.0.0.1", vendor="ngf", username="u", password="p"))
                await db.flush()
                for i, e in enumerate(existing, start=1):
                    db.add(Policy(id=i, device_id=1, source="any", destination="any", service="any",
                                  action="allow", seq=i, enable=True, **e))
                await db.commit()
            await tasks.sync_data_task(1, "policies", incoming)
            async with maker() as db:
                pols = (await db.execute(select(Policy).order_by(Policy.id))).scalars().all()
                logs = (await db.execute(select(ChangeLog))).scalars().all()
                return pols, logs
        finally:
            tasks.SessionLocal = original
            await engine.dispose()
    return asyncio.run(main())


def test_first_sync_links_legacy_rows_by_id_and_keeps_policy_id():
    # 예전 파싱: rule_name에 fw_rule_id가 들어 있고 rule_id는 비어 있음
    pols, logs = _run([{"rule_name": "1001"}], [_incoming(rule_name="web_allow", rule_id="1001")])
    assert [(p.id, p.rule_name, p.rule_id) for p in pols] == [(1, "web_allow", "1001")]
    assert [(l.action, l.object_name) for l in logs] == [("updated", "web_allow")]


def test_rename_on_device_is_update_not_delete_create():
    pols, logs = _run([{"rule_name": "old_name", "rule_id": "1001"}], [_incoming(rule_name="new_name", rule_id="1001")])
    assert [(p.id, p.rule_name) for p in pols] == [(1, "new_name")]
    assert [l.action for l in logs] == ["updated"]


def test_duplicate_names_with_different_ids_are_both_kept():
    pols, logs = _run([], [_incoming(rule_name="same", rule_id="1"), _incoming(rule_name="same", rule_id="2", seq=2)])
    assert sorted(p.rule_id for p in pols) == ["1", "2"]
    assert sorted((l.action, l.object_name) for l in logs) == [("created", "same"), ("created", "same")]


def test_deleted_policy_logged_by_name():
    pols, logs = _run([{"rule_name": "gone", "rule_id": "7"}], [])
    assert pols == []
    assert [(l.action, l.object_name) for l in logs] == [("deleted", "gone")]


def test_unused_ng_usage_merged_by_rule_id_when_names_collide():
    import datetime
    import pandas as pd
    from app.services.analysis.unused_ng_policy import merge_and_enrich

    policy_df = pd.DataFrame([
        {"Rule Name": "same", "Rule ID": "1", "Description": ""},
        {"Rule Name": "same", "Rule ID": "2", "Description": ""},
    ])
    usage_df = pd.DataFrame([
        {"rule_name": "same", "rule_id": "1", "last_hit_date": "2026-12-01", "unused_days": 27},
        {"rule_name": "same", "rule_id": "2", "last_hit_date": None, "unused_days": 99999},
    ])
    out = merge_and_enrich(policy_df, usage_df, datetime.date(2026, 12, 28), use_rule_name_date=False)
    assert out["Unused Days"].tolist() == [27, 99999]


def test_ngf_last_hit_date_carries_rule_id(monkeypatch):
    import pandas as pd
    from app.services.firewall.vendors.ngf import NGFCollector

    c = NGFCollector("h", "u", "p")
    monkeypatch.setattr(c.client, "export_security_rules", lambda: pd.DataFrame([
        {"seq": 1, "rule_name": "web", "rule_id": "1001", "last_hit_date": None}]))
    df = c.export_last_hit_date()
    assert df[["rule_name", "rule_id", "unused_days"]].to_dict(orient="records") == [
        {"rule_name": "web", "rule_id": "1001", "unused_days": 99999}]
