"""증분 분석: 기존 생성정책 감안해 추가 로그를 '이미 허용 / 기존 정책 수정안 / 신규'로 나눈다."""
from app.services.wide_policy.grouping import DEFAULT_SERVICE_GROUPS
from app.services.wide_policy.incremental import avoid_names, plan_increment
from app.services.wide_policy.ipnum import ip_to_int
from app.services.wide_policy.pipeline import run_pipeline
from app.services.wide_policy.types import Candidate, DedupResult, Flow, Limits, PolicyScope


def _r(a, b=None):
    return (ip_to_int(a), ip_to_int(b or a))


def _flow(src, dst, proto, port, app=""):
    return Flow("", "", ip_to_int(src), ip_to_int(dst), proto, port, app)


ORIG = PolicyScope(
    src=[_r("10.0.0.0", "10.255.255.255")], dst=[_r("20.0.0.0", "20.255.255.255")],
    services={"tcp": [(1, 65535)], "udp": [(1, 65535)]}, rule_name="r1",
)
WEB = PolicyScope(
    src=[_r("10.1.1.0", "10.1.1.255")], dst=[_r("20.1.1.1")],
    services={"tcp": [(443, 443)]}, rule_name="r1_Analysis_WEB",
)


def test_split_covered_modify_new():
    flows = [
        _flow("10.1.1.5", "20.1.1.1", "tcp", 443),   # WEB이 이미 허용
        _flow("10.2.2.7", "20.1.1.1", "tcp", 443),   # 서비스·목적지 같음 → WEB에 출발지 추가
        _flow("10.1.1.5", "20.9.9.9", "tcp", 443),   # 목적지 다름 → 신규
        _flow("10.1.1.5", "20.1.1.1", "tcp", 22),    # 서비스 다름 → 신규
    ]
    inc = plan_increment(flows, ORIG, [WEB], Limits(class_c=False))
    assert inc.covered == [flows[0]]
    assert [f for f in inc.rest] == flows[2:]
    assert len(inc.modifications) == 1
    m = inc.modifications[0]
    assert m["policy"] == "r1_Analysis_WEB"
    assert m["add_sources"] == ["10.2.2.7"]
    assert m["flow_count"] == 1


def test_modification_class_c_clipped_to_original_and_minus_existing():
    orig = PolicyScope(src=[_r("10.2.2.0", "10.2.2.100")], dst=ORIG.dst, services=ORIG.services, rule_name="r1")
    web = PolicyScope(src=[_r("10.2.2.0", "10.2.2.9")], dst=[_r("20.1.1.1")],
                      services={"tcp": [(443, 443)]}, rule_name="r1_Analysis_WEB")
    flows = [_flow("10.2.2.50", "20.1.1.1", "tcp", 443)]
    inc = plan_increment(flows, orig, [web], Limits(class_c=True))
    # /24로 열되 원 정책(.0~.100)으로 자르고 기존(.0~.9)은 빼서 .10~.100
    assert inc.modifications[0]["add_sources"] == ["10.2.2.10-10.2.2.100"]


def test_first_matching_existing_policy_wins():
    web2 = PolicyScope(src=[_r("10.3.0.0", "10.3.0.255")], dst=[_r("20.1.1.1")],
                       services={"tcp": [(443, 443)]}, rule_name="r1_Analysis_WEB_2")
    inc = plan_increment([_flow("10.2.2.7", "20.1.1.1", "tcp", 443)], ORIG, [WEB, web2], Limits(class_c=False))
    assert [m["policy"] for m in inc.modifications] == ["r1_Analysis_WEB"]


def _cand(name):
    return Candidate(name=name, group="g", from_zone="any", to_zone="any", sources=[], destinations=[],
                     services=[], applications=[], flow_count=0, src_before=0, dst_before=0,
                     widened=False, base_policy="r1")


def test_avoid_names_renames_collisions_with_existing():
    cands = [_cand("r1_Analysis_WEB"), _cand("r1_Analysis_DB")]
    avoid_names(cands, {"r1_Analysis_WEB", "r1_Analysis_WEB_1"})
    assert [c.name for c in cands] == ["r1_Analysis_WEB_2", "r1_Analysis_DB"]


def test_pipeline_incremental_result():
    dedup = DedupResult(flows=[
        _flow("10.1.1.5", "20.1.1.1", "tcp", 443),
        _flow("10.2.2.7", "20.1.1.1", "tcp", 443),
        _flow("10.1.1.5", "20.1.1.1", "tcp", 22),
        _flow("192.168.1.1", "20.1.1.1", "tcp", 443),  # 원 정책 범위 밖 → 경고
    ], total_rows=4)
    result, xlsx = run_pipeline(dedup, ORIG, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "",
                                existing=[WEB])
    inc = result["incremental"]
    assert inc["existing"] == ["r1_Analysis_WEB"]
    assert inc["covered"] == 1
    assert inc["modifications"][0]["add_sources"] == ["10.2.2.7"]
    assert result["summary"]["out_of_scope"] == 1
    # 신규는 tcp/22 한 건만
    assert sum(c["flow_count"] for c in result["candidates"]) == 1
    assert result["verify"]["missing_count"] == 0 and result["verify"]["over"] == []
    assert "r1_Analysis_WEB\t10.2.2.7" in inc["paste_text"]
    assert xlsx[:2] == b"PK"


def test_pipeline_without_existing_has_no_incremental():
    dedup = DedupResult(flows=[_flow("10.1.1.5", "20.1.1.1", "tcp", 443)], total_rows=1)
    result, _ = run_pipeline(dedup, ORIG, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "")
    assert "incremental" not in result
