"""삭제 워크플로우 설정 API: 조회 상태·경고, 저장 검증(422), 이력·되돌리기, 정규식 시험, YAML 엔드포인트 제거."""
import asyncio
import io
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints import settings as ep
from app.db.session import Base
from app.services.deletion_workflow import config_store as cs

USER = SimpleNamespace(id=1, username="kim")
GSAMS3 = r"RS : (S\d{8}[A-Z0-9]{4}) (\d{8})~(\d{8}) ([a-zA-Z0-9._-]+) ([A-Z]\d+-\d+(?:-v\d+)?) ?([A-Z0-9]+)?"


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


def test_get_returns_status_config_and_warnings():
    body = _run(lambda db: ep.get_deletion_workflow_config(db))
    assert body["status"] == "missing"
    assert body["config"] == cs.default_config()
    assert body["warnings"]


def test_put_invalid_returns_422_with_paths():
    async def scenario(db):
        cfg = cs.default_config()
        cfg["excel_styles"]["header_fill_color"] = "red"
        with pytest.raises(HTTPException) as exc:
            await ep.update_deletion_workflow_config(ep.DeletionWorkflowConfigPayload(config=cfg), db, USER)
        return exc.value

    exc = _run(scenario)
    assert exc.status_code == 422
    assert exc.detail["errors"][0]["path"] == "excel_styles.header_fill_color"


def test_put_history_detail_and_restore():
    async def scenario(db):
        cfg = cs.default_config()
        saved = await ep.update_deletion_workflow_config(ep.DeletionWorkflowConfigPayload(config=cfg), db, USER)
        cfg["timeframes"]["recent_policy_days"] = 30
        await ep.update_deletion_workflow_config(ep.DeletionWorkflowConfigPayload(config=cfg), db, USER)
        history = await ep.list_deletion_workflow_config_history(db)
        detail = await ep.get_deletion_workflow_config_version(1, db)
        restored = await ep.restore_deletion_workflow_config_version(1, db, USER)
        current = await ep.get_deletion_workflow_config(db)
        return saved, history, detail, restored, current

    saved, history, detail, restored, current = _run(scenario)
    assert saved["version"] == 1 and saved["saved_by"] == "kim"
    assert [h["version"] for h in history] == [2, 1]
    assert detail["changed_paths"] == ["timeframes.recent_policy_days"]
    assert restored["version"] == 3 and restored["restored_from"] == 1
    assert current["config"]["timeframes"]["recent_policy_days"] == 90


def test_unknown_version_is_404():
    async def scenario(db):
        with pytest.raises(HTTPException) as exc:
            await ep.get_deletion_workflow_config_version(9, db)
        return exc.value.status_code
    assert _run(scenario) == 404


def test_parsing_test_extracts_fields_from_sample():
    req = ep.ParsingTestRequest(
        request_parsing={**cs.default_config()["policy_processing"]["request_parsing"], "gsams_3_pattern": GSAMS3},
        rule_name="rule-1",
        description="RS : S20260101AB12 20260101~20261231 hong.gd P2026-0001 MIS77",
    )
    body = asyncio.run(ep.test_deletion_workflow_parsing(req))
    assert body["errors"] == []
    assert body["result"]["Request ID"] == "P2026-0001"
    assert body["result"]["Request Type"] == "GROUP"
    assert body["result"]["Request User"] == "hong.gd"
    assert body["result"]["End Date"] == "2026-12-31"


def test_parsing_test_reports_regex_error():
    req = ep.ParsingTestRequest(
        request_parsing={**cs.default_config()["policy_processing"]["request_parsing"], "gsams_3_pattern": "RS : ("},
        rule_name="r", description="d",
    )
    body = asyncio.run(ep.test_deletion_workflow_parsing(req))
    assert body["errors"][0]["path"] == "policy_processing.request_parsing.gsams_3_pattern"
    assert body["result"] is None


def test_import_goes_through_validation():
    async def scenario(db):
        bad = {"version": 1, "config": {"analysis_criteria": {"unused_threshold_days": 0}}}
        upload = UploadFile(file=io.BytesIO(json.dumps(bad).encode()), filename="b.json")
        with pytest.raises(HTTPException) as exc:
            await ep.import_deletion_workflow_config(upload, db, USER)
        return exc.value.status_code, await cs.list_history(db)

    status, history = _run(scenario)
    assert status == 422 and history == []


def test_config_yaml_endpoints_are_removed_but_duplicate_yaml_parser_stays():
    paths = {r.path for r in ep.router.routes}
    assert "/deletion-workflow/config/yaml" not in paths
    assert "/deletion-workflow/parse-yaml" in paths  # 중복정책 예외 표의 Task 15 YAML 붙여넣기
