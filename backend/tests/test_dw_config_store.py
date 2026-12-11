"""삭제 워크플로우 설정 저장소: DB 단일 원천, 저장 시 검증, 변경 이력, fpat.yaml 1회 가져오기."""
import asyncio
import copy
import json

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import crud, schemas
from app.db.session import Base
from app.services.deletion_workflow import config_store as cs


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


async def _put_raw(db, value):
    await crud.settings.create_setting(db, schemas.SettingsCreate(key=cs.SETTINGS_KEY, value=value))


def _valid():
    cfg = cs.default_config()
    rp = cfg["policy_processing"]["request_parsing"]
    rp["gsams_3_pattern"] = r"RS : (\w+) (\d{8})~(\d{8}) (\w+) (\w+-\w+) ?(\w+)?"
    rp["gsams_1_rulename_pattern"] = r"^(\w+)_"
    return cfg


# ── 기본값과 로드 ──────────────────────────────────────────────

def test_default_config_contains_every_key_the_pipeline_reads():
    cfg = cs.default_config()
    assert cfg["file_management"]["max_request_types"] == 5
    assert cfg["policy_processing"]["default_email_domain"]
    assert set(cfg["columns"]) == {"all", "no_history", "date_columns"}
    assert cfg["translated_columns"] == {}
    assert cfg["exceptions"]["policy_rules"] == []
    assert cfg["policy_processing"]["aggregation"]["title_bracket_pattern"]


def test_load_missing_returns_defaults():
    result = _run(lambda db: cs.load_config(db))
    assert result["status"] == "missing"
    assert result["config"] == cs.default_config()


def test_load_merges_stored_values_and_keeps_unknown_keys():
    async def scenario(db):
        await _put_raw(db, json.dumps({"analysis_criteria": {"unused_threshold_days": 30}, "parsing_patterns": {"x": 1}}))
        return await cs.load_config(db)

    result = _run(scenario)
    assert result["status"] == "ok"
    assert result["config"]["analysis_criteria"]["unused_threshold_days"] == 30
    assert result["config"]["timeframes"]["recent_policy_days"] == 90
    assert result["config"]["parsing_patterns"] == {"x": 1}


@pytest.mark.parametrize("raw", ["{not json", "[1, 2]"])
def test_load_corrupt_is_reported_not_replaced(raw):
    async def scenario(db):
        await _put_raw(db, raw)
        return await cs.load_config(db)

    result = _run(scenario)
    assert result["status"] == "corrupt"
    assert result["error"]


def test_load_config_dict_refuses_corrupt_config():
    async def scenario(db):
        await _put_raw(db, "{broken")
        with pytest.raises(cs.DeletionWorkflowConfigError):
            await cs.load_config_dict(db)
    _run(scenario)


# ── 검증 ──────────────────────────────────────────────────────

def _errors(mutate):
    cfg = _valid()
    mutate(cfg)
    return {e["path"] for e in cs.validate_config(cfg)}


def test_valid_config_has_no_errors():
    assert cs.validate_config(_valid()) == []


@pytest.mark.parametrize("mutate, path", [
    (lambda c: c["policy_processing"]["request_parsing"].update(gsams_3_pattern="RS : ("),
     "policy_processing.request_parsing.gsams_3_pattern"),
    (lambda c: c["policy_processing"]["request_parsing"].update(gsams_3_pattern=r"(\w+) (\w+)"),
     "policy_processing.request_parsing.gsams_3_pattern"),
    (lambda c: c["policy_processing"]["request_parsing"].update(gsams_1_rulename_pattern=r"^\w+_"),
     "policy_processing.request_parsing.gsams_1_rulename_pattern"),
    (lambda c: c["policy_processing"]["aggregation"].update(title_bracket_pattern="^"),
     "policy_processing.aggregation.title_bracket_pattern"),
    (lambda c: c["analysis_criteria"].update(unused_threshold_days=0), "analysis_criteria.unused_threshold_days"),
    (lambda c: c["timeframes"].update(recent_policy_days="90"), "timeframes.recent_policy_days"),
    (lambda c: c["file_management"].update(max_request_types=50), "file_management.max_request_types"),
    (lambda c: c["excel_styles"].update(header_fill_color="#E0E0E0"), "excel_styles.header_fill_color"),
    (lambda c: c["file_management"].update(default_extension="xlsx"), "file_management.default_extension"),
    (lambda c: c["file_management"].update(policy_version_format="_v"), "file_management.policy_version_format"),
    (lambda c: c["exceptions"]["policy_rules"].append({"pattern": "(", "reason": ""}), "exceptions.policy_rules.0.pattern"),
    (lambda c: c["exceptions"]["request_ids"].append({"id": " "}), "exceptions.request_ids.0.id"),
    (lambda c: c["exceptions"]["static_list"].append({"name": "r1", "start": "2026-13-01"}), "exceptions.static_list.0.start"),
    (lambda c: c["exceptions"]["static_list"].append({"name": "r1", "start": "2026-05-01", "until": "2026-04-01"}),
     "exceptions.static_list.0.until"),
])
def test_invalid_values_are_reported_by_path(mutate, path):
    assert path in _errors(mutate)


def test_empty_request_patterns_are_allowed():
    cfg = cs.default_config()
    assert cs.validate_config(cfg) == []


def test_legacy_string_exceptions_are_accepted():
    assert _errors(lambda c: c["exceptions"]["static_list"].append("old-rule")) == set()


# ── 점검 경고 ──────────────────────────────────────────────────

def test_warnings_explain_what_will_not_work():
    warnings = cs.config_warnings({**cs.default_config(), "parsing_patterns": {}})
    text = " ".join(warnings)
    assert "신청 정보 인식" in text
    assert "REQUEST_ID" in text
    assert "parsing_patterns" in text


# ── 저장·이력·되돌리기 ─────────────────────────────────────────

def test_save_rejects_invalid_config_without_changing_anything():
    async def scenario(db):
        bad = _valid()
        bad["analysis_criteria"]["unused_threshold_days"] = -1
        with pytest.raises(cs.ConfigValidationError) as exc:
            await cs.save_config(db, bad, "kim")
        return exc.value.errors, await cs.load_config(db), await cs.list_history(db)

    errors, loaded, history = _run(scenario)
    assert errors[0]["path"] == "analysis_criteria.unused_threshold_days"
    assert loaded["status"] == "missing" and history == []


def test_each_save_records_previous_version_with_summary():
    async def scenario(db):
        first = _valid()
        await cs.save_config(db, first, "kim")
        second = copy.deepcopy(first)
        second["analysis_criteria"]["unused_threshold_days"] = 60
        await cs.save_config(db, second, "lee")
        return await cs.list_history(db), await cs.load_config(db)

    history, loaded = _run(scenario)
    assert [h["version"] for h in history] == [2, 1]
    assert history[0]["saved_by"] == "lee"
    assert history[0]["summary"] == ["analysis_criteria"]
    assert "config" not in history[0]
    assert loaded["config"]["analysis_criteria"]["unused_threshold_days"] == 60


def test_history_keeps_latest_twenty():
    async def scenario(db):
        cfg = _valid()
        for days in range(1, 26):
            cfg["analysis_criteria"]["unused_threshold_days"] = days
            await cs.save_config(db, cfg, "kim")
        return await cs.list_history(db)

    history = _run(scenario)
    assert len(history) == cs.HISTORY_LIMIT == 20
    assert history[0]["version"] == 25 and history[-1]["version"] == 6


def test_version_detail_lists_changed_paths_and_restore_makes_new_version():
    async def scenario(db):
        cfg = _valid()
        await cs.save_config(db, cfg, "kim")
        changed = copy.deepcopy(cfg)
        changed["timeframes"]["recent_policy_days"] = 30
        changed["exceptions"]["static_list"].append({"name": "r1"})
        await cs.save_config(db, changed, "lee")
        detail = await cs.get_version(db, 1)
        await cs.restore_version(db, 1, "park")
        return detail, await cs.load_config(db), await cs.list_history(db)

    detail, loaded, history = _run(scenario)
    assert set(detail["changed_paths"]) == {"timeframes.recent_policy_days", "exceptions.static_list"}
    assert loaded["config"]["timeframes"]["recent_policy_days"] == 90
    assert history[0]["version"] == 3 and history[0]["saved_by"] == "park"
    assert history[0]["restored_from"] == 1


def test_get_unknown_version_raises():
    async def scenario(db):
        with pytest.raises(KeyError):
            await cs.get_version(db, 99)
    _run(scenario)


def test_save_can_replace_corrupt_value():
    async def scenario(db):
        await _put_raw(db, "{broken")
        await cs.save_config(db, _valid(), "kim")
        return await cs.load_config(db)

    assert _run(scenario)["status"] == "ok"


def test_merge_exceptions_keeps_rest_of_config():
    """Task 15 자동 반영: 손상된 설정을 {}로 덮어쓰지 않고, 나머지 설정을 보존한다."""
    async def scenario(db):
        cfg = _valid()
        cfg["analysis_criteria"]["unused_threshold_days"] = 45
        await cs.save_config(db, cfg, "kim")
        await cs.update_section(db, ["exceptions", "duplicate_policies"], [{"device_id": 1, "name": "r"}], "Task 15 자동 반영")
        return await cs.load_config(db), await cs.list_history(db)

    loaded, history = _run(scenario)
    assert loaded["config"]["analysis_criteria"]["unused_threshold_days"] == 45
    assert loaded["config"]["exceptions"]["duplicate_policies"] == [{"device_id": 1, "name": "r"}]
    assert history[0]["saved_by"] == "Task 15 자동 반영"


def test_update_section_refuses_corrupt_config():
    async def scenario(db):
        await _put_raw(db, "{broken")
        with pytest.raises(cs.DeletionWorkflowConfigError):
            await cs.update_section(db, ["exceptions", "duplicate_policies"], [], "Task 15 자동 반영")
        return (await crud.settings.get_setting(db, key=cs.SETTINGS_KEY)).value

    assert _run(scenario) == "{broken"


# ── fpat.yaml 1회 가져오기 ─────────────────────────────────────

def test_import_legacy_yaml_once(tmp_path):
    yaml_path = tmp_path / "fpat.yaml"
    yaml_path.write_text("analysis_criteria:\n  unused_threshold_days: 120\n", encoding="utf-8")

    async def scenario(db):
        first = await cs.import_legacy_yaml(db, yaml_path)
        yaml_path.write_text("analysis_criteria:\n  unused_threshold_days: 7\n", encoding="utf-8")
        second = await cs.import_legacy_yaml(db, yaml_path)
        return first, second, await cs.load_config(db), await cs.list_history(db)

    first, second, loaded, history = _run(scenario)
    assert (first, second) == (True, False)
    assert loaded["config"]["analysis_criteria"]["unused_threshold_days"] == 120
    assert [(h["version"], h["saved_by"]) for h in history] == [(1, "fpat.yaml 가져오기")]


def test_import_legacy_yaml_skips_missing_file(tmp_path):
    assert _run(lambda db: cs.import_legacy_yaml(db, tmp_path / "none.yaml")) is False


_LEGACY = {
    "parsing_patterns": {
        "gsams3": {"pattern": r"RS : (\w+) (\d{8})~(\d{8}) (\w+) (\w+-\w+) ?(\w+)?", "group_mapping": {"request_id": 5}},
        "gsams1_rulename": {"pattern": "", "group_mapping": {"request_id": 1}},
        "gsams1_date": {"pattern": r"\d{8}~\d{8}"},
    },
    "application_info_column_mapping": {
        "REQUEST_ID": ["REQUEST_ID", "Request ID", "신청ID"],
        "REQUEST_STATUS": ["REQUEST_STATUS", "신청상태"],
        "TITLE": ["TITLE"],
    },
}


def test_legacy_fpat_keys_fill_empty_new_keys_on_load():
    async def scenario(db):
        await _put_raw(db, json.dumps(_LEGACY, ensure_ascii=False))
        return await cs.load_config(db)
    cfg = _run(scenario)["config"]
    agg = cfg["policy_processing"]["aggregation"]
    assert agg["final_columns"] == ["REQUEST_ID", "REQUEST_STATUS", "TITLE"]
    assert agg["column_mapping"] == {"Request ID": "REQUEST_ID", "신청ID": "REQUEST_ID", "신청상태": "REQUEST_STATUS"}
    rp = cfg["policy_processing"]["request_parsing"]
    assert rp["gsams_3_pattern"] == _LEGACY["parsing_patterns"]["gsams3"]["pattern"]
    assert rp["gsams_1_date_pattern"] == r"\d{8}~\d{8}"
    assert rp["gsams_1_rulename_pattern"] == ""
    assert "application_info_column_mapping" in cfg  # 예전 키는 보존


def test_legacy_keys_never_override_values_already_set():
    stored = copy.deepcopy(_LEGACY)
    stored["policy_processing"] = {
        "request_parsing": {"gsams_3_pattern": "NEW (x)"},
        "aggregation": {"final_columns": ["REQUEST_ID", "REQUEST_STATUS"]},
    }

    async def scenario(db):
        await _put_raw(db, json.dumps(stored, ensure_ascii=False))
        return await cs.load_config(db)
    cfg = _run(scenario)["config"]
    assert cfg["policy_processing"]["request_parsing"]["gsams_3_pattern"] == "NEW (x)"
    assert cfg["policy_processing"]["aggregation"]["final_columns"] == ["REQUEST_ID", "REQUEST_STATUS"]
    assert cfg["policy_processing"]["aggregation"]["column_mapping"] == {}
