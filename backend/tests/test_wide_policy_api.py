"""와이드 정책 분석 API: 대상 정책, CSV 업로드, 옵션 검증, 실행, 결과·다운로드, 서비스 묶음 설정."""
import asyncio
import io
import json
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi import BackgroundTasks, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints import wide_policy as ep
from app.crud import crud_analysis_project as pcrud
from app.db.session import Base
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.analysis_project import AnalysisProject
from app.models.device import Device
from app.models.notification_log import NotificationLog
from app.models.policy import Policy
from app.services.wide_policy.grouping import DEFAULT_SERVICE_GROUPS, SETTING_KEY

USER = SimpleNamespace(id=1, username="kim")
CSV = (
    "src_ip,dest_ip,transport,dest_port,app,from_zone,to_zone,_time\n"
    "10.1.1.1,20.1.1.1,tcp,443,ssl,trust,untrust,2026-12-01\n"
).encode()
MAPPING = {"src_ip": "src_ip", "dst_ip": "dest_ip", "protocol": "transport", "dst_port": "dest_port",
           "application": "app"}


def _run(scenario, setup=True):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                if setup:
                    await _setup(db)
                return await scenario(db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


async def _setup(db):
    db.add(Device(id=1, name="FW1", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
    db.add(Device(id=2, name="FW2", ip_address="10.0.0.2", vendor="paloalto", username="u", password="p"))
    await db.flush()
    db.add(Policy(id=1, device_id=1, seq=2, rule_name="Wide-Any", action="allow", source="any",
                  destination="any", service="any", is_active=True))
    db.add(Policy(id=2, device_id=1, seq=1, rule_name="wide-app", action="allow", source="any",
                  destination="any", service="application-default", application="ssl,web-browsing",
                  from_zone="trust", to_zone="untrust", is_active=True))
    db.add(Policy(id=3, device_id=1, seq=3, rule_name="wide-old", action="allow", source="a",
                  destination="b", service="c", is_active=False))
    db.add(Policy(id=4, device_id=2, seq=1, rule_name="wide-other", action="allow", source="a",
                  destination="b", service="c", is_active=True))
    db.add(AnalysisProject(id=1, module_type="wide_policy_replacement", device_id=1, name="광대역", status="draft"))
    db.add(AnalysisProject(id=2, module_type="deletion_workflow", device_id=1, name="dw", status="draft"))
    await db.flush()
    await db.commit()


def _upload(data: bytes, name: str = "log.csv") -> UploadFile:
    return UploadFile(file=io.BytesIO(data), filename=name)


async def _config(db, project_id=1) -> dict:
    f = await pcrud.get_file(db, project_id, 0, "config")
    return json.loads(f.file_data) if f else {}


async def _put_file(db, task_id, slot, data=b"x", project_id=1):
    await pcrud.upsert_file(db, project_id=project_id, task_id=task_id, slot=slot, filename=slot, data=data)
    await db.commit()


async def _slots(db, project_id=1) -> set:
    return set((await pcrud.get_project_files(db, project_id)).keys())


def _http_error(coro_fn):
    async def scenario(db):
        with pytest.raises(HTTPException) as exc:
            await coro_fn(db)
        return exc.value
    return scenario


# ── 공통: 프로젝트 확인 ─────────────────────────────

def test_missing_project_is_404():
    exc = _run(_http_error(lambda db: ep.get_project_detail(99, db)))
    assert exc.status_code == 404


def test_other_module_project_is_400():
    exc = _run(_http_error(lambda db: ep.get_project_detail(2, db)))
    assert exc.status_code == 400 and exc.detail == "광대역 정책 대체 프로젝트가 아닙니다."


# ── 대상 정책 ─────────────────────────────

def test_target_from_other_device_is_404():
    exc = _run(_http_error(lambda db: ep.set_target(1, ep.TargetIn(policy_id=4), db)))
    assert exc.status_code == 404 and exc.detail == "이 장비의 정책이 아닙니다."


def test_inactive_or_missing_target_is_404():
    for pid in (3, 999):
        exc = _run(_http_error(lambda db: ep.set_target(1, ep.TargetIn(policy_id=pid), db)))
        assert exc.status_code == 404


def test_target_saves_config_and_returns_scope_summary():
    async def scenario(db):
        body = await ep.set_target(1, ep.TargetIn(policy_id=2), db)
        return body, await _config(db)

    body, config = _run(scenario)
    assert body == {"rule_name": "wide-app", "rule_id": None, "unknown_tokens": [], "app_default": True,
                    "applications": ["ssl", "web-browsing"], "zones_checked": True}
    assert config["policy_id"] == 2 and "group_options" not in config


def test_new_target_resets_results_but_keeps_limits():
    async def scenario(db):
        await ep.set_target(1, ep.TargetIn(policy_id=1), db)
        cfg = await _config(db)
        cfg.update(limits={"max_objects": 50, "max_split": 2, "auto_widen": False}, log_period="1주")
        await _put_file(db, 0, "config", json.dumps(cfg).encode())
        await _put_file(db, 3, "result_json")
        await _put_file(db, 3, "result_xlsx")
        await ep.set_target(1, ep.TargetIn(policy_id=1), db)
        same = await _config(db), await _slots(db)
        await ep.set_target(1, ep.TargetIn(policy_id=2), db)
        changed = await _config(db), await _slots(db)
        return same, changed

    (same_cfg, same_slots), (new_cfg, new_slots) = _run(scenario)
    assert same_cfg["limits"] == {"max_objects": 50, "max_split": 2, "auto_widen": False}
    assert (3, "result_json") in same_slots
    assert new_cfg["limits"] == {"max_objects": 50, "max_split": 2, "auto_widen": False}
    assert new_cfg["log_period"] == "1주" and new_cfg["policy_id"] == 2
    assert (3, "result_json") not in new_slots and (3, "result_xlsx") not in new_slots


# ── 정책 검색 ─────────────────────────────

def test_policy_search_is_case_insensitive_active_and_device_scoped():
    async def scenario(db):
        return await ep.search_policies(1, "WIDE", db), await ep.search_policies(1, "", db)

    hits, all_ = _run(scenario)
    assert [p["id"] for p in hits] == [2, 1]  # seq 순, 비활성·다른 장비 제외
    assert set(hits[0]) == {"id", "rule_name", "seq", "source", "destination", "service", "application"}
    assert [p["id"] for p in all_] == [2, 1]


def test_policy_search_alt_matches_either_name():
    # NGF: 예전 분석정책은 `<정책 ID>_Analysis…`, 새 것은 `<정책명>_Analysis…` — 기본 검색은 둘 다 보여 준다
    async def scenario(db):
        for i, name in enumerate(["web_Analysis_A", "1001_Analysis_A", "other"]):
            db.add(Policy(device_id=1, seq=10 + i, rule_name=name, action="allow", source="a",
                          destination="b", service="c", is_active=True))
        await db.commit()
        return (await ep.search_policies(1, "web_Analysis", db, alt="1001_Analysis"),
                await ep.search_policies(1, "web_Analysis", db))

    both, one = _run(scenario)
    assert [p["rule_name"] for p in both] == ["web_Analysis_A", "1001_Analysis_A"]
    assert [p["rule_name"] for p in one] == ["web_Analysis_A"]


def test_policy_search_limits_to_50():
    async def scenario(db):
        for i in range(60):
            db.add(Policy(device_id=1, seq=100 + i, rule_name=f"bulk{i}", action="allow", source="a",
                          destination="b", service="c", is_active=True))
        await db.commit()
        return await ep.search_policies(1, "bulk", db)

    assert len(_run(scenario)) == 50


# ── CSV 업로드 ─────────────────────────────

def test_csv_upload_returns_header_rows_guess_and_clears_cache_and_results():
    async def scenario(db):
        for task_id, slot in ((2, "dedup_cache"), (3, "result_json"), (3, "result_xlsx")):
            await _put_file(db, task_id, slot)
        body = await ep.upload_csv(1, _upload(CSV), db)
        stored = await pcrud.get_file(db, 1, 1, "input_csv")
        return body, stored.file_data, await _slots(db)

    body, stored, slots = _run(scenario)
    assert body["filename"] == "log.csv" and body["size"] == len(CSV)
    assert body["header"][:4] == ["src_ip", "dest_ip", "transport", "dest_port"]
    assert body["rows"] == [["10.1.1.1", "20.1.1.1", "tcp", "443", "ssl", "trust", "untrust", "2026-12-01"]]
    assert body["guess"]["dst_ip"] == "dest_ip" and body["guess"]["application"] == "app"
    assert stored == CSV
    assert slots == {(1, "input_csv")}


def test_csv_limit_is_300mb():
    assert ep.MAX_CSV_BYTES == 300 * 1024 * 1024


def test_csv_over_limit_is_413(monkeypatch):
    monkeypatch.setattr(ep, "MAX_CSV_BYTES", 10)
    monkeypatch.setattr(ep, "_CHUNK", 4)
    exc = _run(_http_error(lambda db: ep.upload_csv(1, _upload(CSV), db)))
    assert exc.status_code == 413 and exc.detail == "300MB 이하 파일만 올릴 수 있습니다."


def test_empty_or_headerless_csv_is_422():
    for data in (b"", b"\n\n", b" , \n1,2\n"):
        exc = _run(_http_error(lambda db: ep.upload_csv(1, _upload(data), db)))
        assert exc.status_code == 422


# ── 옵션 ─────────────────────────────

async def _ready(db, policy_id=1):
    await ep.set_target(1, ep.TargetIn(policy_id=policy_id), db)
    await ep.upload_csv(1, _upload(CSV), db)


def _options(mapping=None, limits=None, log_period="1개월"):
    return ep.OptionsIn(mapping=MAPPING if mapping is None else mapping,
                        log_period=log_period, limits=limits or {})


def test_options_without_csv_is_409():
    async def scenario(db):
        await ep.set_target(1, ep.TargetIn(policy_id=1), db)
        await ep.set_options(1, _options(), db)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 409 and exc.detail == "로그 CSV를 먼저 올려 주세요."


def test_options_save_merges_into_config_and_coerces_limits():
    async def scenario(db):
        await _ready(db)
        body = await ep.set_options(1, _options(
            mapping={**MAPPING, "time": "_time", "src_zone": "", "bogus": "x"},
            limits={"max_objects": "300", "max_split": 3},
        ), db)
        return body, await _config(db)

    body, config = _run(scenario)
    assert config["policy_id"] == 1 and config["log_period"] == "1개월"
    assert config["mapping"] == {**MAPPING, "src_zone": None, "dst_zone": None, "time": "_time"}
    assert config["limits"] == {"max_objects": 300, "max_split": 3, "auto_widen": True, "max_services": 60,
                                "class_c": True}
    assert "group_options" not in config
    assert body == config


@pytest.mark.parametrize("mapping, detail", [
    ({**MAPPING, "dst_port": ""}, "필수 열을 모두 지정해 주세요."),
    ({k: v for k, v in MAPPING.items() if k != "protocol"}, "필수 열을 모두 지정해 주세요."),
    ({**MAPPING, "application": ""}, "필수 열을 모두 지정해 주세요."),
    ({**MAPPING, "dst_port": "port"}, "CSV에 없는 열입니다: port"),
    ({**MAPPING, "time": "when"}, "CSV에 없는 열입니다: when"),
    ({**MAPPING, "src_zone": "from_zone"}, "출발지존과 목적지존 열은 함께 지정해 주세요."),
])
def test_options_mapping_errors_are_422(mapping, detail):
    async def scenario(db):
        await _ready(db)
        await ep.set_options(1, _options(mapping=mapping), db)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 422 and exc.detail == detail


@pytest.mark.parametrize("limits", [
    {"max_objects": 1},
    {"max_objects": 100001},
    {"max_objects": "abc"},
    {"max_objects": 1.5},
    {"max_objects": True},
    {"max_objects": "²"},
    {"max_split": 0},
    {"max_split": 21},
    {"max_split": "-1"},
    {"max_services": 0},
    {"max_services": 1001},
    {"auto_widen": "yes"},
    {"auto_widen": 1},
    {"class_c": "yes"},
])
def test_options_invalid_limits_are_422(limits):
    async def scenario(db):
        await _ready(db)
        await ep.set_options(1, _options(limits=limits), db)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 422 and "객체 한도" in exc.detail


def test_options_limits_defaults_and_bounds():
    async def scenario(db):
        await _ready(db)
        empty = await ep.set_options(1, _options(), db)
        edge = await ep.set_options(1, _options(limits={"max_objects": 2, "max_split": "20", "auto_widen": False, "max_services": 1, "class_c": False}), db)
        top = await ep.set_options(1, _options(limits={"max_objects": 100000, "max_split": 1, "max_services": "1000"}), db)
        return empty, edge, top

    empty, edge, top = _run(scenario)
    assert empty["limits"] == {"max_objects": 500, "max_split": 5, "auto_widen": True, "max_services": 60, "class_c": True}
    assert edge["limits"] == {"max_objects": 2, "max_split": 20, "auto_widen": False, "max_services": 1, "class_c": False}
    assert top["limits"] == {"max_objects": 100000, "max_split": 1, "auto_widen": True, "max_services": 1000,
                             "class_c": True}


def test_options_ignore_legacy_group_options_key():
    async def scenario(db):
        await _ready(db)
        body = ep.OptionsIn.model_validate({"mapping": MAPPING, "log_period": "",
                                            "group_options": {"웹": {"widen": "bad"}}})
        return await ep.set_options(1, body, db)

    config = _run(scenario)
    assert "group_options" not in config and config["limits"]["max_objects"] == 500


# ── 실행 ─────────────────────────────

def test_run_creates_pending_task_schedules_background_and_clears_results():
    async def scenario(db):
        await _ready(db)
        await ep.set_options(1, _options(), db)
        await _put_file(db, 3, "result_json")
        await _put_file(db, 3, "result_xlsx")
        bg = BackgroundTasks()
        body = await ep.run_analysis(1, bg, db, USER)
        task = (await db.execute(select(AnalysisTask))).scalar_one()
        project = await pcrud.get_project(db, 1)
        return body, bg, task, project, await _slots(db)

    body, bg, task, project, slots = _run(scenario)
    assert body == {"analysis_task_id": task.id}
    assert task.task_status == AnalysisTaskStatus.PENDING
    assert task.task_type == AnalysisTaskType.WIDE_POLICY_REPLACEMENT
    assert task.analysis_project_id == 1 and task.device_id == 1 and task.requested_by_username == "kim"
    assert project.status == "running"
    assert [(t.func, t.args) for t in bg.tasks] == [(ep.run_wide_policy_task, (task.id, 1))]
    assert (3, "result_json") not in slots and (3, "result_xlsx") not in slots


@pytest.mark.parametrize("status", [AnalysisTaskStatus.PENDING, AnalysisTaskStatus.IN_PROGRESS])
def test_run_while_running_is_409(status):
    async def scenario(db):
        db.add(AnalysisTask(device_id=1, task_type=AnalysisTaskType.WIDE_POLICY_REPLACEMENT,
                            task_status=status, created_at=ep.get_kst_now(), analysis_project_id=1))
        await db.commit()
        await ep.run_analysis(1, BackgroundTasks(), db, USER)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 409 and exc.detail == "이미 분석이 실행 중입니다."


def test_finished_tasks_do_not_block_run():
    async def scenario(db):
        db.add(AnalysisTask(device_id=1, task_type=AnalysisTaskType.WIDE_POLICY_REPLACEMENT,
                            task_status=AnalysisTaskStatus.FAILURE, created_at=ep.get_kst_now(),
                            analysis_project_id=1))
        await db.commit()
        return await ep.run_analysis(1, BackgroundTasks(), db, USER)

    assert "analysis_task_id" in _run(scenario)


# ── 상세 ─────────────────────────────

def test_detail_empty_project():
    body = _run(lambda db: ep.get_project_detail(1, db))
    assert body == {"config": {}, "csv": None, "header": None, "has_result": False,
                    "running_task_id": None, "vendor": "paloalto", "device_name": "FW1",
                    "policy_missing": False, "target": None, "existing": [], "existing_missing": False,
                    "guess": None}


def test_detail_with_csv_result_and_running_task():
    async def scenario(db):
        await _ready(db)
        await _put_file(db, 3, "result_json", b"{}")
        task = AnalysisTask(device_id=1, task_type=AnalysisTaskType.WIDE_POLICY_REPLACEMENT,
                            task_status=AnalysisTaskStatus.IN_PROGRESS, created_at=ep.get_kst_now(),
                            analysis_project_id=1)
        db.add(task)
        await db.commit()
        return await ep.get_project_detail(1, db), task.id

    body, task_id = _run(scenario)
    assert body["config"]["policy_id"] == 1
    assert body["csv"] == {"filename": "log.csv", "size": len(CSV)}
    assert body["header"][0] == "src_ip"
    assert body["has_result"] is True and body["running_task_id"] == task_id


def test_header_reads_only_the_head_of_large_csv():
    big_row = ("가" * 30 + ",") * 3 + "x\n"  # 멀티바이트 글자가 64KB 경계에 걸치게
    data = ("열1,열2,열3,열4\n" + big_row * 5000).encode()
    assert len(data) > 2 * ep._HEAD_BYTES

    async def scenario(db):
        await _put_file(db, 1, "input_csv", data)
        return await ep.get_project_detail(1, db)

    assert _run(scenario)["header"] == ["열1", "열2", "열3", "열4"]


# ── 결과·다운로드 ─────────────────────────────

def test_result_and_download_404_without_result():
    for fn in (ep.get_result, ep.download_result):
        exc = _run(_http_error(lambda db: fn(1, db)))
        assert exc.status_code == 404


def test_result_returns_stored_json_and_download_uses_project_name():
    async def scenario(db):
        await _put_file(db, 3, "result_json", json.dumps({"summary": {"policy_count": 2}}).encode())
        await _put_file(db, 3, "result_xlsx", b"PK-data")
        return await ep.get_result(1, db), await ep.download_result(1, db)

    result, resp = _run(scenario)
    assert json.loads(result.body) == {"summary": {"policy_count": 2}}
    assert result.media_type == "application/json"
    assert resp.body == b"PK-data"
    assert resp.media_type.startswith("application/vnd.openxmlformats")
    assert quote("광대역_분석정책.xlsx", safe="") in resp.headers["content-disposition"]


def _ngf_result(fz="INT", src=None):
    c = {"name": "W_Analysis_Web", "from_zone": fz, "to_zone": "EXT",
         "sources": src or ["10.1.1.1"], "destinations": ["20.1.1.1"], "services": ["tcp/443"],
         "description": "d"}
    return json.dumps({"candidates": [c]}).encode()


async def _ngf_project(db, result: bytes):
    db.add(Device(id=9, name="NGF1", ip_address="10.0.0.9", vendor="ngf", username="u", password="p"))
    db.add(AnalysisProject(id=9, module_type="wide_policy_replacement", device_id=9, name="엔지에프", status="draft"))
    await db.flush()
    await _put_file(db, 3, "result_json", result, project_id=9)


def test_ngf_downloads_policy_and_group_batch():
    big = [f"10.1.{i // 200}.{i % 200 + 1}" for i in range(61)]

    async def scenario(db):
        await _ngf_project(db, _ngf_result(src=big))
        return (await ep.download_ngf_policies(9, db), await ep.download_ngf_groups(9, db),
                await ep.download_ngf_policies(9, db, inline_groups=True, comment="CHG-1"))

    pol, grp, inline = _run(scenario)
    assert inline.body[:2] == b"PK"
    assert quote("엔지에프_NGF_정책_그룹포함.xlsx", safe="") in inline.headers["content-disposition"]
    assert pol.body[:2] == b"PK" and grp.body[:2] == b"PK"
    assert quote("엔지에프_NGF_정책.xlsx", safe="") in pol.headers["content-disposition"]
    assert quote("엔지에프_NGF_그룹.xlsx", safe="") in grp.headers["content-disposition"]


def test_ngf_download_errors():
    async def no_zone(db):
        await _ngf_project(db, _ngf_result(fz=""))
        return await ep.download_ngf_policies(9, db)

    async def no_group(db):
        await _ngf_project(db, _ngf_result())
        return await ep.download_ngf_groups(9, db)

    assert _run(_http_error(no_zone)).status_code == 409
    assert _run(_http_error(no_group)).status_code == 409
    assert _run(_http_error(lambda db: ep.download_ngf_policies(9, db))).status_code == 404


def test_ngf_download_reuses_existing_object_and_check_reports():
    from openpyxl import load_workbook
    from app.models.network_object import NetworkObject

    async def scenario(db):
        await _ngf_project(db, _ngf_result())
        db.add(NetworkObject(device_id=9, name="web01", ip_address="10.1.1.1", zone="INT",
                             ip_version=4, ip_start=167837953, ip_end=167837953))
        await db.commit()
        return await ep.download_ngf_policies(9, db), await ep.ngf_check(9, db)

    resp, check = _run(scenario)
    ws = load_workbook(io.BytesIO(resp.body)).active
    assert "web01" in [c.value for c in ws[3]]
    assert check["errors"] == [] and check["zone_missing"] is False


def test_ngf_download_rejects_paloalto_project():
    async def scenario(db):
        await _put_file(db, 3, "result_json", _ngf_result())
        return await ep.download_ngf_policies(1, db)

    assert _run(_http_error(scenario)).status_code == 400


# ── 서비스 묶음 ─────────────────────────────

def test_service_groups_default():
    body = _run(lambda db: ep.get_service_groups(db), setup=False)
    assert body == {"groups": DEFAULT_SERVICE_GROUPS, "is_default": True}
    assert all(g["code"] for g in body["groups"])


def test_service_groups_put_without_code_is_422():
    exc = _run(_http_error(lambda db: ep.put_service_groups(
        [{"name": "웹", "services": ["tcp/80"], "applications": []}], db, USER)), setup=False)
    assert exc.status_code == 422
    assert "영어 코드" in exc.detail


def test_service_groups_put_invalid_is_422_with_validator_message():
    exc = _run(_http_error(lambda db: ep.put_service_groups(
        [{"name": "a", "code": "A", "services": ["tcp/80"]}, {"name": "b", "code": "B", "services": ["tcp/80"]}], db, USER)), setup=False)
    assert exc.status_code == 422
    assert exc.detail == "서비스 'tcp/80'이(가) 묶음 'a'와(과) 'b'에 중복되었습니다."


def test_service_groups_put_saves_logs_and_delete_resets():
    groups = [{"name": "웹", "code": "Web", "services": ["tcp/80"], "applications": ["web-browsing"]}]

    async def scenario(db):
        saved = await ep.put_service_groups(groups, db, USER)
        again = await ep.put_service_groups(groups, db, USER)  # 기존 설정 갱신 경로
        loaded = await ep.get_service_groups(db)
        logs = (await db.execute(select(NotificationLog))).scalars().all()
        reset = await ep.reset_service_groups(db, USER)
        after = await ep.get_service_groups(db)
        return saved, again, loaded, logs, reset, after

    saved, again, loaded, logs, reset, after = _run(scenario, setup=False)
    assert saved == again == {"groups": groups, "is_default": False}
    assert loaded == {"groups": groups, "is_default": False}
    assert len(logs) == 2 and logs[0].username == "kim" and logs[0].user_id == 1
    assert reset == after == {"groups": DEFAULT_SERVICE_GROUPS, "is_default": True}


# ── 등록·라벨 ─────────────────────────────

def test_router_is_registered():
    from fastapi import FastAPI
    from app.api.api_v1.api import api_router
    app_ = FastAPI()
    app_.include_router(api_router)
    paths = set(app_.openapi()["paths"])
    assert "/wide-policy/projects/{project_id}/run" in paths
    assert "/wide-policy/service-groups" in paths


def test_task_type_label():
    from app.api.api_v1.endpoints.analysis import _TASK_TYPE_LABELS
    assert _TASK_TYPE_LABELS["wide_policy_replacement"] == "광대역 정책 대체"


# ── 삭제·비활성화된 대상 정책 ─────────────────────────────

async def _drop_policy(db, policy_id, delete):
    policy = await db.get(Policy, policy_id)
    if delete:
        await db.delete(policy)
    else:
        policy.is_active = False
    await db.commit()


@pytest.mark.parametrize("delete", [True, False])
def test_options_with_vanished_target_is_409(delete):
    async def scenario(db):
        await _ready(db)
        await _drop_policy(db, 1, delete)
        await ep.set_options(1, _options(), db)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 409 and exc.detail == "대상 정책을 다시 선택해 주세요."


@pytest.mark.parametrize("delete", [True, False])
def test_detail_reports_policy_missing(delete):
    async def scenario(db):
        before = (await ep.get_project_detail(1, db))["policy_missing"]
        await ep.set_target(1, ep.TargetIn(policy_id=1), db)
        ok = (await ep.get_project_detail(1, db))["policy_missing"]
        await _drop_policy(db, 1, delete)
        gone = (await ep.get_project_detail(1, db))["policy_missing"]
        return before, ok, gone

    assert _run(scenario) == (False, False, True)


def test_detail_returns_target_like_put_target():
    async def scenario(db):
        put = await ep.set_target(1, ep.TargetIn(policy_id=2), db)
        return put, (await ep.get_project_detail(1, db))["target"]

    put, target = _run(scenario)
    assert target == put
    assert target["rule_name"] == "wide-app" and target["applications"] == ["ssl", "web-browsing"]


@pytest.mark.parametrize("delete", [True, False])
def test_detail_target_is_none_when_policy_vanished(delete):
    async def scenario(db):
        await ep.set_target(1, ep.TargetIn(policy_id=1), db)
        await _drop_policy(db, 1, delete)
        return await ep.get_project_detail(1, db)

    body = _run(scenario)
    assert body["policy_missing"] is True and body["target"] is None


def test_detail_returns_guess_from_csv_header():
    async def scenario(db):
        up = await ep.upload_csv(1, _upload(CSV), db)
        return up["guess"], (await ep.get_project_detail(1, db))["guess"]

    up_guess, guess = _run(scenario)
    assert guess == up_guess
    assert guess["dst_ip"] == "dest_ip" and guess["protocol"] == "transport"


# ── 최종 검토 반영: 허용 정책만 대상 ─────────────────────────────

MSG_ALLOW_ONLY = "허용(allow) 정책만 대상으로 고를 수 있습니다."
MSG_RUNNING = "분석이 실행 중이라 바꿀 수 없습니다. 끝난 뒤 다시 시도해 주세요."


async def _add_policy(db, pid, action, rule_name):
    db.add(Policy(id=pid, device_id=1, seq=10 + pid, rule_name=rule_name, action=action, source="any",
                  destination="any", service="any", is_active=True))
    await db.commit()


def test_policy_search_returns_only_allow_policies():
    async def scenario(db):
        await _add_policy(db, 10, "deny", "wide-deny")
        await _add_policy(db, 11, "drop", "wide-drop")
        await _add_policy(db, 12, "Allow", "wide-upper")
        return await ep.search_policies(1, "wide", db)

    assert [p["id"] for p in _run(scenario)] == [2, 1, 12]


@pytest.mark.parametrize("action", ["deny", "drop", "reset-client", ""])
def test_target_non_allow_policy_is_422(action):
    async def scenario(db):
        await _add_policy(db, 10, action, "wide-deny")
        await ep.set_target(1, ep.TargetIn(policy_id=10), db)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 422 and exc.detail == MSG_ALLOW_ONLY


def test_run_with_target_changed_to_deny_is_422():
    async def scenario(db):
        await _ready(db)
        await ep.set_options(1, _options(), db)
        policy = await db.get(Policy, 1)
        policy.action = "deny"
        await db.commit()
        await ep.run_analysis(1, BackgroundTasks(), db, USER)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 422 and exc.detail == MSG_ALLOW_ONLY


@pytest.mark.parametrize("delete", [True, False])
def test_run_with_vanished_target_is_409(delete):
    async def scenario(db):
        await _ready(db)
        await ep.set_options(1, _options(), db)
        await _drop_policy(db, 1, delete)
        await ep.run_analysis(1, BackgroundTasks(), db, USER)

    exc = _run(_http_error(scenario))
    assert exc.status_code == 409 and exc.detail == "대상 정책을 다시 선택해 주세요."


# ── 최종 검토 반영: 실행 중 입력 변경 막기 ─────────────────────────────

async def _start_running(db, status=AnalysisTaskStatus.IN_PROGRESS):
    db.add(AnalysisTask(device_id=1, task_type=AnalysisTaskType.WIDE_POLICY_REPLACEMENT,
                        task_status=status, created_at=ep.get_kst_now(), analysis_project_id=1))
    await db.commit()


@pytest.mark.parametrize("action", ["target", "csv", "options"])
@pytest.mark.parametrize("status", [AnalysisTaskStatus.PENDING, AnalysisTaskStatus.IN_PROGRESS])
def test_inputs_cannot_change_while_running(action, status):
    async def scenario(db):
        await _ready(db)
        await ep.set_options(1, _options(), db)
        before = await _config(db)
        await _start_running(db, status)
        with pytest.raises(HTTPException) as exc:
            if action == "target":
                await ep.set_target(1, ep.TargetIn(policy_id=2), db)
            elif action == "csv":
                await ep.upload_csv(1, _upload(CSV + b"10.1.1.2,20.1.1.1,tcp,80,web,trust,untrust,x\n", "new.csv"), db)
            else:
                await ep.set_options(1, _options(log_period="바뀜"), db)
        csv = await pcrud.get_file_head(db, 1, 1, "input_csv", 0)
        return exc.value, before, await _config(db), csv[0]

    exc, before, after, csv_name = _run(scenario)
    assert exc.status_code == 409 and exc.detail == MSG_RUNNING
    assert after == before and csv_name == "log.csv"


# ── 증분 분석: 기존 분석정책 ─────────────────────────────

def test_existing_saves_sorted_by_seq_and_clears_results():
    async def scenario(db):
        await ep.set_target(1, ep.TargetIn(policy_id=1), db)
        await _put_file(db, 3, "result_json", b"{}")
        body = await ep.set_existing(1, ep.ExistingIn(policy_ids=[2]), db)
        return body, await _config(db), await _slots(db), await ep.get_project_detail(1, db)

    body, config, slots, detail = _run(scenario)
    assert [p["id"] for p in body] == [2]
    assert config["existing_policy_ids"] == [2]
    assert (3, "result_json") not in slots
    assert [p["rule_name"] for p in detail["existing"]] == ["wide-app"] and detail["existing_missing"] is False


def test_existing_empty_removes_key():
    async def scenario(db):
        await ep.set_existing(1, ep.ExistingIn(policy_ids=[2]), db)
        await ep.set_existing(1, ep.ExistingIn(policy_ids=[]), db)
        return await _config(db)

    assert "existing_policy_ids" not in _run(scenario)


def test_existing_rejects_target_other_device_and_inactive():
    async def target_itself(db):
        await ep.set_target(1, ep.TargetIn(policy_id=1), db)
        await ep.set_existing(1, ep.ExistingIn(policy_ids=[1]), db)

    assert _run(_http_error(target_itself)).status_code == 422
    for pid in (3, 4, 999):
        exc = _run(_http_error(lambda db: ep.set_existing(1, ep.ExistingIn(policy_ids=[pid]), db)))
        assert exc.status_code == 404


def test_detail_reports_existing_missing():
    async def scenario(db):
        await ep.set_existing(1, ep.ExistingIn(policy_ids=[2]), db)
        (await db.get(Policy, 2)).is_active = False
        await db.commit()
        return await ep.get_project_detail(1, db)

    detail = _run(scenario)
    assert detail["existing"] == [] and detail["existing_missing"] is True
