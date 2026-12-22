"""와이드 정책 분석 전체 실행(run_pipeline)과 백그라운드 태스크."""
import asyncio
import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.crud import crud_analysis_project as pcrud
from app.db.session import Base
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.analysis_project import AnalysisProject
from app.models.device import Device
from app.models.policy import Policy
from app.models.policy_members import PolicyAddressMember, PolicyServiceMember
from app.services.wide_policy import tasks as wp_tasks
from app.services.wide_policy.grouping import DEFAULT_SERVICE_GROUPS
from app.services.wide_policy.ipnum import ip_to_int
from app.services.wide_policy.pipeline import run_pipeline
from app.services.wide_policy.types import DedupResult, Flow, Limits, PolicyScope

SRC = (ip_to_int("10.0.0.0"), ip_to_int("10.255.255.255"))
DST = (ip_to_int("20.0.0.0"), ip_to_int("20.255.255.255"))


def _flow(src, dst, proto, port, app=""):
    return Flow("", "", ip_to_int(src), ip_to_int(dst), proto, port, app)


DEDUP_FIXTURE = DedupResult(
    flows=[
        _flow("10.1.1.1", "20.1.1.1", "tcp", 443),
        _flow("10.1.1.2", "20.1.1.1", "tcp", 80),
        _flow("10.1.2.1", "20.1.1.5", "tcp", 1521),
        _flow("10.1.1.1", "20.2.2.2", "udp", 53),
        _flow("10.1.1.3", "20.3.3.3", "tcp", 40000),
        _flow("192.168.1.1", "20.1.1.1", "tcp", 443),
    ],
    other_protocol=[_flow("10.1.1.1", "20.1.1.1", "icmp", 0)],
    total_rows=9,
    bad_rows=1,
    bad_examples=[(5, "bad")],
    time_min="2026-12-01 00:00:01",
    time_max="2026-12-07 23:59:59",
)

SCOPE_FIXTURE = PolicyScope(
    src=[SRC], dst=[DST],
    services={"tcp": [(1, 65535)], "udp": [(1, 65535)]},
    rule_name="r1",
)


def test_pipeline_end_to_end_numbers():
    result, xlsx = run_pipeline(DEDUP_FIXTURE, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    assert result["summary"]["unique_flows"] == 6 and result["summary"]["out_of_scope"] == 1
    assert result["verify"]["missing_count"] == 0 and result["verify"]["over"] == []
    assert result["paste_text"].startswith("정책명\t")
    assert xlsx[:2] == b"PK"


def test_pipeline_ngf_adds_zones_description_and_summary():
    from dataclasses import replace
    scope = replace(SCOPE_FIXTURE, from_zone="INT", to_zone="EXT")
    result, _ = run_pipeline(DEDUP_FIXTURE, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "", "ngf")
    c = result["candidates"][0]
    assert (c["from_zone"], c["to_zone"]) == ("INT", "EXT")
    assert c["description"].startswith("분석정책 / 기준정책: r1")
    assert result["ngf"] == {"group_count": 0, "zone_missing": False, "service_over": [], "errors": [], "warnings": []}


def test_pipeline_paloalto_has_no_ngf_summary():
    result, _ = run_pipeline(DEDUP_FIXTURE, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    assert "ngf" not in result


def test_pipeline_summary_and_shapes():
    result, _ = run_pipeline(DEDUP_FIXTURE, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    s = result["summary"]
    assert s["total_rows"] == 9 and s["in_scope"] == 5 and s["other_protocol"] == 1 and s["bad_rows"] == 1
    assert s["time_min"] == "2026-12-01 00:00:01" and s["time_max"] == "2026-12-07 23:59:59"
    assert s["policy_count"] == len(result["candidates"])
    assert s["object_count_before"] == sum(c["src_before"] + c["dst_before"] for c in result["candidates"])
    assert s["object_count_after"] == sum(len(c["sources"]) + len(c["destinations"]) for c in result["candidates"])
    assert result["candidates"][0]["key"] == "웹|any|any"
    assert result["scope"] == {"rule_name": "r1", "unknown_tokens": [], "app_default": False,
                               "applications": None, "zones_checked": False}
    flow, reason = result["out_of_scope_examples"][0]
    assert flow == DEDUP_FIXTURE.flows[5].to_dict() and reason == "출발지 범위 밖"
    # 로그 기간이 비어 있으면 CSV 시간 범위로 채운다
    assert "로그 2026-12-01~2026-12-07" in result["paste_text"]


def test_pipeline_limits_and_explicit_log_period():
    result, _ = run_pipeline(DEDUP_FIXTURE, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS,
                             Limits(class_c=False, max_objects=2, max_split=1, auto_widen=False), "2026-11")
    web = next(c for c in result["candidates"] if c["key"] == "웹|any|any")
    # 웹: 출발지 10.1.1.1·10.1.1.2(CIDR 하나로 안 됨 → 객체 2개) + 목적지 1개 = 3 > 2 → 출발지 /24로 축약
    assert (web["prefix"], web["part"], web["parts"], web["over_limit"], web["widened"]) == (24, 1, 1, False, False)
    assert web["sources"] == ["10.1.1.0/24"]
    assert "로그 2026-11" in result["paste_text"]
    assert result["verify"]["missing_count"] == 0 and result["verify"]["over"] == []


def test_pipeline_candidates_have_split_fields():
    result, _ = run_pipeline(DEDUP_FIXTURE, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    for c in result["candidates"]:
        assert {"prefix", "part", "parts", "over_limit", "widened"} <= set(c)


def test_task_reads_limits_from_config_and_ignores_group_options(monkeypatch):
    seen = {}
    real = wp_tasks.run_pipeline

    def spy(dedup, scope, groups, limits, log_period, vendor="paloalto", service_names=None, existing=None):
        seen["limits"] = limits
        seen["service_names"] = service_names
        seen["existing"] = existing
        return real(dedup, scope, groups, limits, log_period, vendor, service_names, existing)

    monkeypatch.setattr(wp_tasks, "run_pipeline", spy)
    config = {**CONFIG, "limits": {"max_objects": 7, "max_split": 2},
              "group_options": {"웹|any|any": {"widen": True, "target": 1}}}
    task, _, _ = _run(monkeypatch, config=config, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.SUCCESS, task.error_message
    assert seen["limits"] == Limits(max_objects=7, max_split=2, auto_widen=True)
    assert seen["service_names"] == {}  # 팔로알토는 장비 서비스 색인을 넘긴다(테스트 DB엔 없음)


# ── 백그라운드 태스크 ────────────────────────────────────────────────────────

CSV = (
    "src_ip,dest_ip,transport,dest_port,_time\n"
    "10.1.1.1,20.1.1.1,tcp,443,2026-12-01 00:00:01\n"
    "10.1.1.2,20.1.1.1,tcp,80,2026-12-02 00:00:01\n"
    "10.1.1.1,20.1.1.1,tcp,443,2026-12-03 00:00:01\n"
    "192.168.1.1,20.1.1.1,tcp,443,2026-12-04 00:00:01\n"
).encode()
MAPPING = {"src_ip": "src_ip", "dst_ip": "dest_ip", "protocol": "transport",
           "dst_port": "dest_port", "time": "_time"}
CONFIG = {"policy_id": 1, "mapping": MAPPING, "log_period": ""}


async def _setup(maker, csv=CSV, config=CONFIG):
    async with maker() as db:
        db.add(Device(id=1, name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
        await db.flush()
        db.add(Policy(id=1, device_id=1, rule_name="r1", action="allow", source="x", destination="y",
                      service="z", is_active=True))
        await db.flush()
        db.add(PolicyAddressMember(device_id=1, policy_id=1, direction="source", token="10.0.0.0/8",
                                   token_type="ipv4_range", ip_start=SRC[0], ip_end=SRC[1]))
        db.add(PolicyAddressMember(device_id=1, policy_id=1, direction="destination", token="20.0.0.0/8",
                                   token_type="ipv4_range", ip_start=DST[0], ip_end=DST[1]))
        db.add(PolicyServiceMember(device_id=1, policy_id=1, token="tcp/1-65535", token_type="proto_port",
                                   protocol="tcp", port_start=1, port_end=65535))
        db.add(AnalysisProject(id=1, module_type="wide_policy_replacement", device_id=1, name="p"))
        await db.flush()
        if config is not None:
            await pcrud.upsert_file(db, project_id=1, task_id=0, slot="config", filename="config.json",
                                    data=json.dumps(config).encode())
        if csv is not None:
            await pcrud.upsert_file(db, project_id=1, task_id=1, slot="input_csv", filename="log.csv", data=csv)
        await db.commit()


async def _new_task(maker) -> int:
    async with maker() as db:
        t = AnalysisTask(device_id=1, task_type=AnalysisTaskType.WIDE_POLICY_REPLACEMENT,
                         task_status=AnalysisTaskStatus.PENDING, created_at=datetime(2026, 12, 14),
                         analysis_project_id=1)
        db.add(t)
        await db.commit()
        return t.id


def _run(monkeypatch, csv=CSV, config=CONFIG, runs=1, inspect=None):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(wp_tasks, "SessionLocal", maker)
        try:
            await _setup(maker, csv, config)
            task_ids = []
            for _ in range(runs):
                tid = await _new_task(maker)
                await wp_tasks.run_wide_policy_task(tid, 1)
                task_ids.append(tid)
            async with maker() as db:
                return await inspect(db, task_ids)
        finally:
            await engine.dispose()
    return asyncio.run(main())


async def _state(db, task_ids):
    task = (await db.execute(select(AnalysisTask).where(AnalysisTask.id == task_ids[-1]))).scalar_one()
    project = await pcrud.get_project(db, 1)
    files = await pcrud.get_project_files(db, 1)
    return task, project, files


def test_task_runs_against_memory_db(monkeypatch):
    task, project, files = _run(monkeypatch, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.SUCCESS, task.error_message
    assert task.started_at is not None and task.completed_at is not None
    assert project.status == "completed"
    result_json, result_xlsx = files[(3, "result_json")], files[(3, "result_xlsx")]
    assert result_json.analysis_task_id == task.id and result_xlsx.analysis_task_id == task.id
    assert result_xlsx.file_data[:2] == b"PK"
    result = json.loads(result_json.file_data)
    assert result["summary"]["unique_flows"] == 3 and result["summary"]["out_of_scope"] == 1
    assert result["verify"]["missing_count"] == 0
    assert (2, "dedup_cache") in files


def test_task_reuses_dedup_cache(monkeypatch):
    calls = []
    real = wp_tasks.dedup_flows

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(wp_tasks, "dedup_flows", counting)
    task, _, _ = _run(monkeypatch, runs=2, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.SUCCESS, task.error_message
    assert len(calls) == 1


def test_task_fails_cleanly_without_csv(monkeypatch):
    task, project, files = _run(monkeypatch, csv=None, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.FAILURE
    assert task.error_message == "로그 CSV를 먼저 올려 주세요."
    assert project.status != "completed"
    assert (3, "result_json") not in files


def test_task_fails_cleanly_without_policy(monkeypatch):
    task, _, _ = _run(monkeypatch, config={**CONFIG, "policy_id": None}, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.FAILURE
    assert task.error_message == "대상 정책을 먼저 선택해 주세요."


def test_wide_policy_tasks_hidden_from_quick_history():
    from app.crud.crud_analysis import PROJECT_MODULE_TASK_TYPES
    assert PROJECT_MODULE_TASK_TYPES == {"deletion_workflow", "wide_policy_replacement"}
    assert AnalysisTaskType.WIDE_POLICY_REPLACEMENT.value == "wide_policy_replacement"


def test_task_failure_after_partial_work_records_error(monkeypatch):
    task, project, files = _run(monkeypatch, config={**CONFIG, "policy_id": 99}, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.FAILURE
    assert task.error_message == "정책을 찾을 수 없습니다: 99"
    assert project.status != "completed" and (3, "result_json") not in files


def test_cache_helpers_round_trip_and_reject():
    key = {"csv_sha1": "abc", "mapping": MAPPING, "use_zones": False}
    blob = wp_tasks._encode_cache(key, DEDUP_FIXTURE)
    assert wp_tasks._load_cache(blob, key) == DEDUP_FIXTURE
    assert wp_tasks._load_cache(blob, {**key, "csv_sha1": "other"}) is None
    assert wp_tasks._load_cache(b"not gzip", key) is None


def test_task_failure_resets_project_status_to_draft(monkeypatch):
    import sys
    real_setup = _setup

    async def running_setup(maker, csv=CSV, config=CONFIG):
        await real_setup(maker, csv, config)
        async with maker() as db:
            await pcrud.update_project_status(db, await pcrud.get_project(db, 1), "running")
            await db.commit()

    monkeypatch.setattr(sys.modules[__name__], "_setup", running_setup)
    task, project, _ = _run(monkeypatch, csv=None, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.FAILURE
    assert project.status == "draft"


def _ftp_dedup(flows):
    return DedupResult(flows=flows, other_protocol=[], total_rows=len(flows), bad_rows=0,
                       bad_examples=[], time_min=None, time_max=None)


def _scope(tcp):
    return PolicyScope(src=[SRC], dst=[DST], services={"tcp": tcp}, rule_name="r1")


def test_ftp_data_random_port_excluded_when_policy_opens_tcp21():
    flows = [
        _flow("10.1.1.1", "20.1.1.1", "tcp", 50100, "ftp"),   # 로그에 tcp/21이 없어도 제외
        _flow("10.1.1.2", "20.1.1.2", "tcp", 50001, "FTP"),
        _flow("10.1.1.2", "20.1.1.2", "tcp", 443, "ssl"),
    ]
    result, _ = run_pipeline(_ftp_dedup(flows), SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    services = {s for c in result["candidates"] for s in c["services"]}
    assert services == {"tcp/443"}
    assert result["summary"]["ftp_data_excluded"] == 2
    assert result["verify"]["missing_count"] == 0
    reasons = [r for _, r in result["out_of_scope_examples"]]
    assert reasons == ["FTP 데이터 통신(제외)"] * 2


def test_ftp_data_reason_replaces_service_out_of_scope_for_tcp20_100():
    flows = [_flow("10.1.1.1", "20.1.1.1", "tcp", 50100, "ftp"),
             _flow("192.168.1.1", "20.1.1.1", "tcp", 50100, "ftp")]
    result, _ = run_pipeline(_ftp_dedup(flows), _scope([(20, 100)]), DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    reasons = [r for _, r in result["out_of_scope_examples"]]
    assert reasons == ["FTP 데이터 통신(제외)", "출발지 범위 밖"]
    assert result["summary"]["ftp_data_excluded"] == 1


def test_ftp_random_port_kept_when_policy_lacks_tcp21_or_not_ftp():
    flows = [
        _flow("10.1.1.1", "20.1.1.1", "tcp", 50100, "web-browsing"),  # ftp 앱 아님
        _flow("10.1.1.1", "20.1.1.1", "tcp", 1000, "ftp"),            # 1024 이하
        _flow("10.1.1.1", "20.1.1.1", "tcp", 50000, "ftp"),           # 묶음표(DB) 포트
    ]
    result, _ = run_pipeline(_ftp_dedup(flows), SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    assert result["summary"]["ftp_data_excluded"] == 0 and result["summary"]["out_of_scope"] == 0
    no21 = [_flow("10.1.1.1", "20.1.1.1", "tcp", 50100, "ftp")]
    result, _ = run_pipeline(_ftp_dedup(no21), _scope([(1000, 65535)]), DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    assert result["summary"]["ftp_data_excluded"] == 0 and result["summary"]["in_scope"] == 1


def test_unidentified_app_random_port_guessed_as_ftp_data_when_pair_has_ftp_control():
    flows = [
        _flow("10.1.1.1", "20.2.2.2", "tcp", 21, "ftp"),
        _flow("10.1.1.1", "20.2.2.2", "tcp", 61148, "insufficient-data"),
        _flow("10.1.1.1", "20.2.2.2", "tcp", 61149, "unknown-tcp"),
        _flow("10.1.1.1", "20.2.2.2", "tcp", 61150, "incomplete"),
        _flow("10.1.1.1", "20.2.2.2", "tcp", 61151, "ssl"),             # ssl은 추정하지 않음
        _flow("10.1.1.1", "20.2.2.2", "tcp", 3306, "unknown-tcp"),       # 묶음표(DB) 포트
        _flow("10.1.1.1", "20.2.2.2", "tcp", 900, "unknown-tcp"),        # 1024 이하
        _flow("10.1.1.9", "20.2.2.2", "tcp", 61152, "unknown-tcp"),      # 같은 쌍에 ftp 제어 없음
        _flow("20.2.2.2", "10.1.1.1", "tcp", 61153, "unknown-tcp"),      # 반대 방향(액티브) 제외 안 함
    ]
    result, _ = run_pipeline(_ftp_dedup(flows), SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    reasons = sorted(r for _, r in result["out_of_scope_examples"])
    assert reasons.count("FTP 데이터 추정(미식별 앱, 제외)") == 3
    assert result["summary"]["ftp_data_guessed"] == 3
    assert result["summary"]["ftp_data_excluded"] == 0
    services = {s for c in result["candidates"] for s in c["services"]}
    assert not any(s.startswith("tcp/6114") and s.endswith(("48", "49", "50")) for s in services)


def test_unidentified_app_not_guessed_when_policy_lacks_tcp21():
    flows = [_flow("10.1.1.1", "20.2.2.2", "tcp", 21, "ftp"),
             _flow("10.1.1.1", "20.2.2.2", "tcp", 61148, "unknown-tcp")]
    scope = PolicyScope(src=[SRC], dst=[DST], services={"tcp": [(1, 20), (22, 65535)]}, rule_name="r1")
    result, _ = run_pipeline(_ftp_dedup(flows), scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    assert result["summary"]["ftp_data_guessed"] == 0


def test_coverage_vs_original_policy_as_ratios():
    flows = [_flow("10.1.1.1", "20.1.1.1", "tcp", 443), _flow("10.1.1.2", "20.1.1.2", "tcp", 443)]
    result, xlsx = run_pipeline(_ftp_dedup(flows), SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    # 원 정책 출발지·목적지 각 /8(2^24). 분석정책은 출발지 2개 × 목적지 2개
    cov = result["summary"]["coverage"]
    assert cov["src"] == 2 / 2**24 and cov["dst"] == 2 / 2**24 and cov["pairs"] == 4 / 2**48
    assert [c["coverage"] for c in result["candidates"]] == [4 / 2**48]
    import io
    import openpyxl
    assert openpyxl.load_workbook(io.BytesIO(xlsx)).sheetnames[0] == "결과 요약"


def test_paste_text_uses_existing_service_names():
    result, _ = run_pipeline(DEDUP_FIXTURE, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "",
                             service_names={("tcp", 443, 443): "HTTPS_OBJ"})
    assert "HTTPS_OBJ" in result["paste_text"]
    # 화면 후보는 리터럴 그대로(검증·NGF 배치가 리터럴을 쓴다)
    assert all("HTTPS_OBJ" not in c["services"] for c in result["candidates"])


def test_icmp_ping_flows_become_icmp_policy_others_stay_manual():
    from dataclasses import replace
    dedup = replace(DEDUP_FIXTURE, other_protocol=[
        _flow("10.1.1.1", "20.1.1.1", "icmp", 0, "ping"),
        _flow("10.1.1.2", "20.1.1.1", "icmp", 0, "echo-unknown"),
        _flow("10.1.1.3", "20.1.1.1", "gre", 0, ""),
    ])
    scope = replace(SCOPE_FIXTURE, service_any=True, services={})
    result, _ = run_pipeline(dedup, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    icmp = [c for c in result["candidates"] if c["name"].endswith("_Icmp")]
    assert len(icmp) == 1 and icmp[0]["sources"] == ["10.1.1.1"]
    assert result["summary"]["other_protocol"] == 2
    assert result["verify"]["missing_count"] == 0 and result["verify"]["over"] == []


def test_icmp_ping_out_of_scope_when_policy_service_tcp_only():
    from dataclasses import replace
    dedup = replace(DEDUP_FIXTURE, other_protocol=[_flow("10.1.1.1", "20.1.1.1", "icmp", 0, "ping")])
    result, _ = run_pipeline(dedup, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    assert not any(c["name"].endswith("_Icmp") for c in result["candidates"])
    assert result["summary"]["other_protocol"] == 0
    assert any(r == "서비스 범위 밖" and f["protocol"] == "icmp" for f, r in result["out_of_scope_examples"])


def test_icmp_follows_service_groups_table():
    from dataclasses import replace
    dedup = replace(DEDUP_FIXTURE, other_protocol=[
        _flow("10.1.1.1", "20.1.1.1", "icmp", 0, "ping"),
        _flow("10.1.1.2", "20.1.1.1", "icmp", 0, "traceroute"),
    ])
    scope = replace(SCOPE_FIXTURE, service_any=True, services={})
    result, _ = run_pipeline(dedup, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    icmp = [c for c in result["candidates"] if c["name"].endswith("_Icmp")]
    assert icmp and icmp[0]["applications"] == ["ping", "traceroute"]
    assert result["summary"]["other_protocol"] == 0
    # 묶음표에 ICMP 묶음이 없으면 ICMP는 모두 수동 확인
    no_icmp = [g for g in DEFAULT_SERVICE_GROUPS if g["services"] != ["icmp"]]
    result, _ = run_pipeline(dedup, scope, no_icmp, Limits(class_c=False), "")
    assert not any(c["name"].endswith("_Icmp") for c in result["candidates"])
    assert result["summary"]["other_protocol"] == 2


def test_task_incremental_uses_existing_policies(monkeypatch):
    # 배선 확인용: 원 정책 자신을 기존 생성정책으로 주면 범위 안 통신이 모두 '이미 허용'
    task, _, files = _run(monkeypatch, config={**CONFIG, "existing_policy_ids": [1]}, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.SUCCESS, task.error_message
    result = json.loads(files[(3, "result_json")].file_data)
    assert result["incremental"]["existing"] == ["r1"] and result["incremental"]["covered"] == 2
    assert result["candidates"] == []


def test_task_fails_when_existing_policy_vanished(monkeypatch):
    task, _, _ = _run(monkeypatch, config={**CONFIG, "existing_policy_ids": [99]}, inspect=_state)
    assert task.task_status == AnalysisTaskStatus.FAILURE
    assert task.error_message == wp_tasks.MSG_EXISTING_GONE
