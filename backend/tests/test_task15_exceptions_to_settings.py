"""Task 15 미사용예외 자동 반영이 나머지 설정을 보존하고, 손상된 설정을 덮어쓰지 않는지 확인."""
import asyncio
import datetime
import io

import pandas as pd
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import crud, schemas
from app.db.session import Base
from app.services.deletion_workflow import config_store as cs
from app.services.deletion_workflow.config_bridge import save_task15_exceptions_to_settings


def _xlsx():
    buf = io.BytesIO()
    pd.DataFrame({"Rule Name": ["r1", "r2"], "미사용예외": [True, False]}).to_excel(
        buf, sheet_name="중복정책정리", index=False)
    return [("task15.xlsx", buf.getvalue())]


def _run(scenario):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                return await scenario(db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_task15_adds_exceptions_and_keeps_other_settings():
    async def scenario(db):
        cfg = cs.default_config()
        cfg["analysis_criteria"]["unused_threshold_days"] = 45
        await cs.save_config(db, cfg, "kim")
        await save_task15_exceptions_to_settings(db, 3, _xlsx(), datetime.date(2026, 1, 1), 90)
        return await cs.load_config(db), await cs.list_history(db)

    loaded, history = _run(scenario)
    assert loaded["config"]["analysis_criteria"]["unused_threshold_days"] == 45
    assert [(e["device_id"], e["name"], e["expires_at"]) for e in loaded["config"]["exceptions"]["duplicate_policies"]] == [
        (3, "r1", "2026-04-01")]
    assert history[0]["saved_by"] == "Task 15 자동 반영"


def test_task15_does_not_overwrite_corrupt_settings():
    async def scenario(db):
        await crud.settings.create_setting(db, schemas.SettingsCreate(key=cs.SETTINGS_KEY, value="{broken"))
        with pytest.raises(cs.DeletionWorkflowConfigError):
            await save_task15_exceptions_to_settings(db, 3, _xlsx(), datetime.date(2026, 1, 1), 90)
        return (await crud.settings.get_setting(db, key=cs.SETTINGS_KEY)).value

    assert _run(scenario) == "{broken"
