"""후보 정책 생성과 누락·과허용 검증."""
import random
import re

from app.services.wide_policy.builder import (
    build_candidates,
    group_key,
    policy_base_name,
    sanitize_rule_name,
)
from app.services.wide_policy.grouping import (
    DEFAULT_SERVICE_GROUPS,
    OTHER_APPS,
    OTHER_SERVICES,
    group_of,
    make_classifier,
)
from app.services.wide_policy.ipnum import ip_to_int, literal_to_ranges, merge_ranges
from app.services.wide_policy.scope import out_of_scope_reason
from app.services.wide_policy.types import (
    Candidate,
    Flow,
    Limits,
    PolicyScope,
    VerifyResult,
)
from app.services.wide_policy.verify import verify

FULL = (0, 2**32 - 1)


def ip(s):
    return ip_to_int(s)


def _flow(sz="trust", dz="untrust", src="10.1.1.1", dst="192.168.1.1", proto="tcp", port=443, app=""):
    return Flow(sz, dz, ip(src), ip(dst), proto, port, app)


SCOPE = PolicyScope(
    src=[(ip("10.0.0.0"), ip("10.255.255.255"))],
    dst=[(ip("192.168.0.0"), ip("192.168.255.255"))],
    services={"tcp": [(1, 65535)]},
    from_zones={"trust", "dmz"},
    to_zones={"untrust"},
    rule_name="Wide_Rule_A",
)
SCOPE_ANY = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="Wide_Rule_A")
NARROW_SCOPE = PolicyScope(
    src=[(ip("10.1.1.0"), ip("10.1.1.255"))],
    dst=[(ip("192.168.1.0"), ip("192.168.1.255"))],
    services={"tcp": [(443, 443), (1433, 1433)]},
    from_zones={"trust", "dmz"},
    to_zones={"untrust"},
    rule_name="Wide_Rule_A",
)
SCOPE_APPDEFAULT_SSL = PolicyScope(
    src=[FULL], dst=[FULL], app_default=True, applications={"ssl"}, rule_name="Wide_Rule_A"
)
SCOPE_NGF = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="Wide_Rule_A")

FLOWS = [
    _flow(src="10.1.1.1", port=443),
    _flow(src="10.1.1.2", port=443),
    _flow(src="10.1.1.3", port=1433),
    _flow(sz="dmz", src="10.1.1.4", port=443),
]
MANY_WEB_FLOWS = [
    _flow(src=f"10.{a}.{b}.1", dst=f"172.16.{b}.{a + 1}", port=443)
    for a in range(4) for b in range(6)
]


# --- 브리프 테스트 ---

def test_one_candidate_per_group_and_zone_pair():
    c = build_candidates(FLOWS, SCOPE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert [x.name for x in c] == ["Wide_Rule_A_Analysis_Web_1", "Wide_Rule_A_Analysis_Web_2", "Wide_Rule_A_Analysis_DB"]
    assert [(x.from_zone, x.to_zone) for x in c] == [("dmz", "untrust"), ("trust", "untrust"), ("trust", "untrust")]
    assert all(x.base_policy == "Wide_Rule_A" for x in c)


def test_candidates_cover_all_flows_and_stay_in_scope():
    c = build_candidates(FLOWS, SCOPE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    v = verify(c, FLOWS, SCOPE)
    assert v.missing == [] and v.over == []


def test_verify_detects_over_permission():
    c = build_candidates(FLOWS, SCOPE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    c[0].sources = ["0.0.0.0/0"]
    assert verify(c, FLOWS, NARROW_SCOPE).over


def test_limits_apply_per_bucket():
    # 웹: 단일 IP면 출발지 24 + 목적지(CIDR로 센 개수) > 29 → 목적지 일부 덩어리만 넓혀 맞춘다.
    # 출발지는 띄엄띄엄해 넓혀도 줄지 않으니 단일 IP 그대로. DB는 단일 IP 그대로
    flows = MANY_WEB_FLOWS + [_flow(src="10.0.0.1", port=1433), _flow(src="10.0.0.2", port=1433)]
    c = build_candidates(flows, SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False, max_objects=29, max_split=1))
    web = next(x for x in c if x.group == "웹")
    assert len(web.sources) == 24 and len(web.sources) + len(web.destinations) <= 29 and not web.over_limit
    assert web.destinations[0] == "172.16.0.0/22" and web.prefix == 22
    db = next(x for x in c if x.group == "DB")
    assert db.prefix == 32 and db.sources == ["10.0.0.1", "10.0.0.2"]  # 범위 객체 대신 단일 IP


def test_split_candidates_names_and_fields():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="R")
    flows = [_flow(src="10.1.1.1", dst="20.0.0.1", port=443), _flow(src="10.1.2.1", dst="20.0.1.1", port=80),
             _flow(src="10.1.3.1", dst="20.0.2.1", port=443)]
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False, max_objects=4, auto_widen=False))
    assert [x.name for x in c] == ["R_Analysis_Web_1", "R_Analysis_Web_2"]
    assert [(x.part, x.parts, x.prefix, x.over_limit, x.widened) for x in c] == [
        (1, 2, 32, False, False), (2, 2, 32, False, False)]
    assert c[0].sources == ["10.1.1.1", "10.1.2.1"] and c[0].destinations == ["20.0.0.1", "20.0.1.1"]
    assert c[0].services == ["tcp/80", "tcp/443"] and c[1].services == ["tcp/443"]
    assert (c[0].flow_count, c[0].src_before, c[0].dst_before) == (2, 2, 2)
    assert (c[1].flow_count, c[1].src_before, c[1].dst_before) == (1, 1, 1)
    v = verify(c, flows, scope)
    assert v.missing == [] and v.over == []


def test_no_split_has_no_suffix_and_single_part():
    c = build_candidates([_flow(port=443)], SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert c[0].name == "Wide_Rule_A_Analysis_Web"
    assert (c[0].part, c[0].parts, c[0].prefix, c[0].over_limit) == (1, 1, 32, False)


def test_widened_and_over_limit_flags():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="R")
    flows = [_flow(src=f"10.1.{b}.{h}", dst="20.0.0.1") for b in range(0, 16, 2) for h in (1, 9)]
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False, max_objects=4, max_split=1))
    assert c[0].prefix < 24 and (c[0].widened, c[0].over_limit) == (True, False)
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False, max_objects=4, max_split=1, auto_widen=False))
    assert (c[0].prefix, c[0].widened, c[0].over_limit) == (24, False, True)


def test_split_long_rule_name_keeps_part_suffix():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="R" * 80)
    flows = [_flow(src="10.1.1.1", dst="20.0.0.1"), _flow(src="10.1.3.1", dst="20.0.2.1")]
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False, max_objects=2, auto_widen=False))
    assert [x.name[-2:] for x in c] == ["_1", "_2"]
    assert all(len(x.name) <= 63 and "_Analysis_Web_" in x.name for x in c)
    assert len({x.name for x in c}) == 2


def test_long_rule_name_keeps_code_and_part_suffix_unique():
    rule = "Very-Long-Rule-" + "x" * 65
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name=rule,
                        from_zones={"a", "b"}, to_zones={"c"})
    flows = [_flow(sz=z, dz="c", src=f"10.1.{i}.1", dst=f"20.0.{i}.1")
             for z in ("a", "b") for i in (1, 3, 5)]
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False, max_objects=2, auto_widen=False))
    assert len(c) > 2
    assert all(len(x.name) <= 63 and "_Web" in x.name for x in c)
    assert len({x.name for x in c}) == len(c)
    assert all(x.name.rsplit("_", 1)[-1].isdigit() for x in c)


def test_app_default_policy_uses_application_default_service():
    c = build_candidates([_flow(app="ssl", port=443)], SCOPE_APPDEFAULT_SSL, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert c[0].services == ["application-default"] and c[0].applications == ["ssl"]


def test_ngf_candidate_has_empty_zones():
    # R6: NGF는 vendor 인자로 구분
    c = build_candidates([_flow(sz="", dz="")], SCOPE_NGF, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), vendor="ngf")
    assert (c[0].from_zone, c[0].to_zone) == ("", "")


def test_ngf_candidate_uses_base_policy_zones():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="Wide_Rule_A",
                        from_zone="INT", to_zone="EXT")
    c = build_candidates([_flow(sz="", dz="")], scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), vendor="ngf")
    assert (c[0].from_zone, c[0].to_zone) == ("INT", "EXT")


# --- 생성 세부 ---

def test_group_key_format():
    assert group_key("웹", "trust", "untrust") == "웹|trust|untrust"


def test_empty_flow_zone_uses_scope_zones_sorted_or_any():
    c = build_candidates([_flow(sz="", dz="")], SCOPE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert (c[0].from_zone, c[0].to_zone) == ("dmz,trust", "untrust")
    c = build_candidates([_flow(sz="", dz="")], SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert (c[0].from_zone, c[0].to_zone) == ("any", "any")


def test_rule_name_sanitized():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="광대역 정책#1")
    for flow in (_flow(port=443), _flow(port=873), _flow(port=40000)):
        name = build_candidates([flow], scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))[0].name
        assert "_Analysis_" in name
        assert re.fullmatch(r"[A-Za-z0-9_.-]+", name) and len(name) <= 63


def test_name_helpers():
    assert sanitize_rule_name("Wide Rule#A.1-x") == "Wide_Rule-A.1-x"
    assert policy_base_name("Wide Rule", "Web") == "Wide_Rule_Analysis_Web"


def test_candidate_name_english_for_tail_groups():
    scope = PolicyScope(src=[FULL], dst=[FULL], app_default=True, rule_name="R")
    flows = [_flow(app="ssl", port=443), _flow(app="x-app", port=873), _flow(app="", port=40000)]
    names = [x.name for x in build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))]
    assert names == ["R_Analysis_Web", "R_Analysis_OtherApps", "R_Analysis_OtherServices"]


def test_name_sanitizes_space_and_middle_dot():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="Wide Rule A")
    c = build_candidates([_flow(port=389)], scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert c[0].name == "Wide_Rule_A_Analysis_Auth"
    assert c[0].group == "인증·디렉터리"
    c = build_candidates([_flow(port=873)], scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert c[0].name == "Wide_Rule_A_Analysis_OtherServices"


def test_order_groups_then_other_apps_then_other_services():
    scope = PolicyScope(src=[FULL], dst=[FULL], app_default=True, rule_name="R")
    flows = [
        _flow(port=40000, app=""),          # 기타 서비스 (앱 없음 → 포트 기준)
        _flow(port=873, app=""),            # 기타 서비스
        _flow(port=5555, app="weird-app"),  # 기타 애플리케이션
        _flow(port=22, app="ssh"),          # 원격접속
        _flow(port=443, app="ssl"),         # 웹
    ]
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert [x.group for x in c] == ["웹", "원격접속", OTHER_APPS, OTHER_SERVICES]


def test_services_tcp_before_udp_and_random_as_range():
    flows = [_flow(proto="udp", port=53), _flow(proto="tcp", port=53),
             _flow(port=40000), _flow(port=51000)]
    c = build_candidates(flows, SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    dns = next(x for x in c if x.group == "DNS")
    assert dns.services == ["tcp/53", "udp/53"]
    rnd = next(x for x in c if x.group == OTHER_SERVICES)
    assert rnd.services == ["tcp/40000-51000"]


def test_other_services_low_ports_single_high_ports_range_in_one_policy():
    flows = [_flow(port=873), _flow(port=900), _flow(port=40000), _flow(port=51000), _flow(proto="udp", port=5000)]
    c = build_candidates(flows, SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert [x.group for x in c] == [OTHER_SERVICES]
    assert c[0].services == ["tcp/873", "tcp/900", "tcp/40000-51000", "udp/5000"]


def test_random_range_clipped_to_scope_services():
    scope = PolicyScope(src=[FULL], dst=[FULL], services={"tcp": [(1024, 45000), (49000, 65535)]}, rule_name="R")
    c = build_candidates([_flow(port=40000), _flow(port=51000)], scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert c[0].services == ["tcp/40000-45000", "tcp/49000-51000"]


def test_protocol_without_allowed_ranges_is_skipped():
    # R7: 서비스 any가 아니고 udp 허용 범위가 없으면 udp 통신은 버리고 verify가 누락으로 알린다
    scope = PolicyScope(src=[FULL], dst=[FULL], services={"tcp": [(53, 53)]}, rule_name="R")
    flows = [_flow(proto="tcp", port=53, src="10.0.0.1"), _flow(proto="udp", port=53, src="10.0.0.2")]
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert len(c) == 1 and c[0].services == ["tcp/53"] and c[0].sources == ["10.0.0.1"]
    assert c[0].flow_count == 1
    v = verify(c, flows, scope)
    assert v.missing == [flows[1]] and v.over == []


def test_address_literals_and_counts():
    flows = [_flow(src="10.1.1.1", dst="192.168.1.1"), _flow(src="10.1.1.9", dst="192.168.1.1"),
             _flow(src="10.1.1.9", dst="192.168.1.1", port=80)]
    c = build_candidates(flows, SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert len(c) == 1
    x = c[0]
    assert x.sources == ["10.1.1.1", "10.1.1.9"] and x.destinations == ["192.168.1.1"]
    assert (x.src_before, x.dst_before, x.flow_count, x.widened, x.prefix) == (2, 1, 3, False, 32)
    assert x.services == ["tcp/80", "tcp/443"] and x.applications == ["any"]


def test_applications_are_sorted_logged_values():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, applications={"ssl", "web-browsing"}, rule_name="R")
    flows = [_flow(port=443, app="web-browsing"), _flow(port=80, app="ssl"), _flow(port=8080, app="ssl")]
    c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert c[0].applications == ["ssl", "web-browsing"]


def test_name_suffix_for_three_zone_pairs_in_zone_order():
    flows = [_flow(sz="z3"), _flow(sz="z1"), _flow(sz="z2")]
    c = build_candidates(flows, SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert [(x.name, x.from_zone) for x in c] == [
        ("Wide_Rule_A_Analysis_Web_1", "z1"), ("Wide_Rule_A_Analysis_Web_2", "z2"), ("Wide_Rule_A_Analysis_Web_3", "z3")]


def test_empty_flows_give_no_candidates():
    assert build_candidates([], SCOPE, DEFAULT_SERVICE_GROUPS, Limits(class_c=False)) == []


# --- 검증 세부 ---

def _cand(**kw):
    base = dict(name="c", group="웹", from_zone="trust", to_zone="untrust",
                sources=["10.1.1.0/24"], destinations=["192.168.1.0/24"], services=["tcp/443"],
                applications=["any"], flow_count=1, src_before=1, dst_before=1, widened=False,
                base_policy="Wide_Rule_A")
    base.update(kw)
    return Candidate(**base)


def test_verify_flow_matched_by_any_candidate():
    flows = [_flow(port=443), _flow(port=80)]
    c = [_cand(name="a", services=["tcp/1-100"]), _cand(name="b"), _cand(name="c2", services=["tcp/443"])]
    assert verify(c, flows, SCOPE).missing == []


def test_verify_missing_when_port_zone_or_address_differ():
    flows = [_flow(port=444), _flow(sz="dmz"), _flow(src="10.1.2.1"), _flow(dst="192.168.2.1")]
    v = verify([_cand()], flows, SCOPE)
    assert v.missing == flows


def test_verify_zone_any_and_empty_flow_zone_match():
    v = verify([_cand(from_zone="any", to_zone="")], [_flow(sz="dmz", dz="x")], SCOPE_ANY)
    assert v.missing == []
    v = verify([_cand()], [_flow(sz="", dz="")], SCOPE_ANY)
    assert v.missing == []
    v = verify([_cand(from_zone="dmz,trust")], [_flow(sz="trust")], SCOPE)
    assert v.missing == []


def test_verify_application_match():
    c = [_cand(applications=["ssl"])]
    assert verify(c, [_flow(app="SSL")], SCOPE_ANY).missing == []
    assert verify(c, [_flow(app="web-browsing")], SCOPE_ANY).missing == [_flow(app="web-browsing")]


def test_verify_application_default_service_match():
    c = [_cand(services=["application-default"], applications=["ssl"])]
    assert verify(c, [_flow(port=9999, app="ssl")], SCOPE_APPDEFAULT_SSL).missing == []
    assert verify(c, [_flow(port=443, app="dns")], SCOPE_APPDEFAULT_SSL).missing


def test_verify_over_reasons():
    over = verify([_cand(sources=["10.0.0.0/8"])], [], NARROW_SCOPE).over
    assert over == [("c", "출발지 10.0.0.0/8 이(가) 원 정책 범위 밖")]
    over = verify([_cand(destinations=["192.168.0.0-192.168.1.255"])], [], NARROW_SCOPE).over
    assert over == [("c", "목적지 192.168.0.0-192.168.1.255 이(가) 원 정책 범위 밖")]
    over = verify([_cand(services=["tcp/443-444"])], [], NARROW_SCOPE).over
    assert over == [("c", "서비스 tcp/443-444 이(가) 원 정책 범위 밖")]
    over = verify([_cand(services=["udp/443"])], [], NARROW_SCOPE).over
    assert over == [("c", "서비스 udp/443 이(가) 원 정책 범위 밖")]
    over = verify([_cand(services=["application-default"])], [], NARROW_SCOPE).over
    assert len(over) == 1 and "application-default" in over[0][1]


def test_verify_service_any_allows_any_port_literal():
    assert verify([_cand(services=["udp/1-65535"])], [], SCOPE_ANY).over == []


def test_verify_zone_over():
    over = verify([_cand(from_zone="trust,inside")], [], SCOPE).over
    assert over == [("c", "출발지 존 inside 이(가) 원 정책 범위 밖")]
    assert verify([_cand(to_zone="any")], [], SCOPE).over
    assert verify([_cand(from_zone="any", to_zone="any")], [], SCOPE_ANY).over == []


def test_verify_applications_r4():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, applications={"ssl"}, rule_name="R")
    assert verify([_cand(applications=["SSL"])], [], scope).over == []
    assert verify([_cand(applications=["any"])], [], scope).over
    assert verify([_cand(applications=[])], [], scope).over
    assert verify([_cand(applications=["ssl", ""])], [], scope).over
    assert verify([_cand(applications=["dns"])], [], scope).over


def test_verify_flags_empty_or_unparsable_lists():
    assert verify([_cand(sources=[])], [], SCOPE_ANY).over
    assert verify([_cand(services=[])], [], SCOPE_ANY).over
    assert verify([_cand(sources=["bogus"])], [], SCOPE_ANY).over
    assert verify([_cand(services=["tcp:443"])], [], SCOPE_ANY).over


# --- 직렬화 ---

def test_types_round_trip():
    c = _cand()
    assert Candidate.from_dict(c.to_dict()) == c
    c = _cand(prefix=20, part=2, parts=3, over_limit=True)
    assert Candidate.from_dict(c.to_dict()) == c
    old = {k: v for k, v in _cand().to_dict().items() if k not in ("prefix", "part", "parts", "over_limit")}
    assert Candidate.from_dict(old) == _cand()
    v = VerifyResult(missing=[_flow()], over=[("c", "사유")])
    assert VerifyResult.from_dict(v.to_dict()) == v


# --- 분류기 ---

def test_make_classifier_matches_group_of():
    rnd = random.Random(7)
    apps = ["", "ssl", "SSH", "dns", "weird", "mysql", "ntp"]
    groups = DEFAULT_SERVICE_GROUPS + [{"name": "범위", "code": "Range", "services": ["tcp/20000-20100"], "applications": ["x-app"]}]
    flows = [Flow("a", "b", 1, 2, rnd.choice(["tcp", "udp"]),
                  rnd.choice([rnd.randint(0, 65535), rnd.choice([22, 53, 123, 443, 1024, 1025, 20050])]),
                  rnd.choice(apps)) for _ in range(3000)]
    for by_app in (False, True):
        f = make_classifier(groups, by_app)
        assert [f(x) for x in flows] == [group_of(x, groups, by_app) for x in flows]


# --- 무작위 성질 ---

def _rand_ranges(rnd, lo, hi, n, max_len):
    out = []
    for _ in range(n):
        s = rnd.randint(lo, hi)
        out.append((s, min(hi, s + rnd.randint(0, max_len))))
    return merge_ranges(out)


def test_random_property_no_missing_no_over():
    rnd = random.Random(20261214)
    base = ip("10.0.0.0")
    zones = ["trust", "dmz", "untrust", "mgmt"]
    for trial in range(120):
        app_default = rnd.random() < 0.2
        service_any = not app_default and rnd.random() < 0.2
        apps = None if rnd.random() < 0.5 else set(rnd.sample(["ssl", "ssh", "dns", "mysql", "weird"], 3))
        scope = PolicyScope(
            src=_rand_ranges(rnd, base, base + 2**18, 3, 2**12),
            dst=_rand_ranges(rnd, base, base + 2**18, 3, 2**12),
            services={} if service_any or app_default else {
                "tcp": _rand_ranges(rnd, 1, 65535, 4, 3000), "udp": _rand_ranges(rnd, 1, 65535, 2, 500)},
            service_any=service_any,
            app_default=app_default,
            applications=apps,
            from_zones=None if rnd.random() < 0.3 else set(rnd.sample(zones, 2)),
            to_zones=None if rnd.random() < 0.3 else set(rnd.sample(zones, 2)),
            rule_name=f"R {trial}",
        )
        vendor = rnd.choice(["paloalto", "ngf"])
        if vendor == "ngf":
            # load_policy_scope와 같게: NGF는 존 제한 없음, 원 정책 존 문자열만 가짐
            scope.from_zones = scope.to_zones = None
            scope.from_zone, scope.to_zone = "INT", "EXT"
        flows = []
        while len(flows) < 60:
            s = rnd.choice(scope.src)
            d = rnd.choice(scope.dst)
            proto = rnd.choice(["tcp", "udp"])
            if scope.services:
                pr = rnd.choice(scope.services[proto])
                port = rnd.randint(pr[0], pr[1])
            else:
                port = rnd.choice([rnd.randint(1, 65535), 443, 53, 22, 3306])
            fz = rnd.choice([""] + sorted(scope.from_zones or zones))
            tz = rnd.choice([""] + sorted(scope.to_zones or zones))
            if vendor == "ngf":
                fz = tz = ""  # NGF 프로젝트는 로그 존 열을 받지 않는다
            app = rnd.choice(sorted(apps)) if apps else rnd.choice(["", "ssl", "dns", "zzz"])
            f = Flow(fz, tz, rnd.randint(*s), rnd.randint(*d), proto, port, app)
            assert out_of_scope_reason(f, scope) is None
            flows.append(f)
        limits = Limits(class_c=rnd.random() < 0.5, max_objects=rnd.choice([2, 3, 5, 20, 500]), max_split=rnd.randint(1, 5),
                        auto_widen=rnd.random() < 0.7)
        c = build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, limits, vendor=vendor)
        v = verify(c, flows, scope)
        assert v.missing == [], (trial, v.missing[:3])
        assert v.over == [], (trial, v.over[:3])
        assert sum(x.flow_count for x in c) == len(flows)
        assert len({x.name for x in c}) == len(c)


# --- 정책명 중복 (fix round 1) ---

def test_suffixed_names_never_collide_with_existing_names():
    groups = [{"name": "웹", "code": "Web", "services": ["tcp/443"], "applications": []},
              {"name": "웹_1", "code": "Web_1", "services": ["tcp/8443"], "applications": []}]
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="R")
    flows = [_flow(sz="z1", port=443), _flow(sz="z2", port=443), _flow(sz="z1", port=8443)]
    c = build_candidates(flows, scope, groups, Limits(class_c=False))
    names = [x.name for x in c]
    assert len(set(names)) == len(names) == 3
    assert names == ["R_Analysis_Web_2", "R_Analysis_Web_3", "R_Analysis_Web_1"]
    v = verify(c, flows, scope)
    assert v.missing == [] and v.over == []


def test_verify_flags_duplicate_names():
    over = verify([_cand(name="x"), _cand(name="x"), _cand(name="y")], [], SCOPE_ANY).over
    assert over == [("x", "정책명 중복")]


# --- PAN-OS 정책명 63자 제한 (final review) ---

def test_long_rule_name_is_truncated_to_63_chars_and_stays_unique():
    long_rule = "R" * 80
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name=long_rule)
    groups = [{"name": "웹", "code": "Web", "services": ["tcp/443"], "applications": []}]
    flows = [_flow(sz=f"z{i}", port=443) for i in range(12)] + [_flow(port=873), _flow(port=40000)]
    c = build_candidates(flows, scope, groups, Limits(class_c=False))
    names = [x.name for x in c]
    assert all(len(n) <= 63 for n in names), [len(n) for n in names]
    assert len(set(names)) == len(names) == 13  # 873·40000은 기타 서비스 한 정책
    assert names[0].startswith("RRR") and "_Analysis_Web" in names[0] and names[0].endswith("_1")
    assert any(n.endswith("_12") for n in names)
    v = verify(c, flows, scope)
    assert v.missing == [] and v.over == []


def test_short_names_are_unchanged_by_truncation():
    c = build_candidates([_flow(port=443)], SCOPE_ANY, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    assert c[0].name == "Wide_Rule_A_Analysis_Web"


def test_services_over_limit_collapse_to_min_max_range_per_protocol():
    flows = [_flow(port=p) for p in (80, 443, 873, 3389)] + [_flow(proto="udp", port=53)]
    c = build_candidates(flows, SCOPE_ANY, [], Limits(class_c=False, max_services=3))
    assert len(c) == 1 and c[0].services == ["tcp/80-3389", "udp/53"]
    assert c[0].services_widened is True
    assert verify(c, flows, SCOPE_ANY).over == []


def test_services_under_limit_untouched():
    flows = [_flow(port=p) for p in (80, 443)]
    c = build_candidates(flows, SCOPE_ANY, [], Limits(class_c=False, max_services=2))
    assert c[0].services == ["tcp/80", "tcp/443"] and c[0].services_widened is False


def test_services_still_over_after_range_use_base_policy_service_names():
    allowed = [(10 * i, 10 * i + 1) for i in range(1, 6)]   # tcp/10-11, 20-21, ... 50-51
    scope = PolicyScope(src=[FULL], dst=[FULL], services={"tcp": allowed}, rule_name="R",
                        service_tokens=["svc-grp-A"])
    flows = [_flow(port=p) for p in (10, 20, 30, 40, 50)]
    c = build_candidates(flows, scope, [], Limits(class_c=False, max_services=3))
    assert c[0].services == ["svc-grp-A"] and c[0].services_widened is True
    v = verify(c, flows, scope)
    assert v.missing == [] and v.over == []


def test_services_still_over_without_fewer_base_names_keeps_ranges():
    allowed = [(10 * i, 10 * i + 1) for i in range(1, 6)]
    scope = PolicyScope(src=[FULL], dst=[FULL], services={"tcp": allowed}, rule_name="R",
                        service_tokens=[f"tcp-{i}" for i in range(5)])
    flows = [_flow(port=p) for p in (10, 20, 30, 40, 50)]
    c = build_candidates(flows, scope, [], Limits(class_c=False, max_services=3))
    assert c[0].services == ["tcp/10-11", "tcp/20-21", "tcp/30-31", "tcp/40-41", "tcp/50"]
    assert c[0].services_widened is True


def test_services_over_limit_with_base_any_uses_any():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="R", service_tokens=["any"])
    flows = [_flow(port=80), _flow(proto="udp", port=53)]
    c = build_candidates(flows, scope, [], Limits(class_c=False, max_services=1))
    assert c[0].services == ["any"]
    v = verify(c, flows, scope)
    assert v.missing == [] and v.over == []


def test_candidate_objects_are_sorted():
    rnd = random.Random(3)
    flows = [_flow(src=f"10.{rnd.randrange(4)}.{rnd.randrange(256)}.{rnd.randrange(1, 255)}",
                   dst=f"20.{rnd.randrange(4)}.{rnd.randrange(256)}.{rnd.randrange(1, 255)}",
                   proto=rnd.choice(["tcp", "udp"]), port=rnd.choice([443, 53, 22, 900, 41000, 45000]))
             for _ in range(800)]
    for lim in (Limits(class_c=False), Limits(class_c=False, max_objects=40), Limits(class_c=False, max_objects=40, max_services=2)):
        for c in build_candidates(flows, SCOPE_ANY, DEFAULT_SERVICE_GROUPS, lim):
            for side in (c.sources, c.destinations):
                keys = [literal_to_ranges(x)[0] for x in side]
                assert keys == sorted(keys), c.name
            svc = [({"tcp": 0, "udp": 1}[s.split("/")[0]], int(s.split("/")[1].split("-")[0])) for s in c.services]
            assert svc == sorted(svc), c.name


def _overlaps(ranges):
    rs = sorted(ranges)
    return any(b[0] <= a[1] for a, b in zip(rs, rs[1:]))


def test_candidate_objects_never_overlap_within_policy():
    """넓힌 블록 안에 단일 IP가 또 들어가는 식의 겹침이 정책 안에 없어야 한다(출발지·목적지·서비스)."""
    base, dbase = ip("10.0.0.0"), ip("192.168.0.0")
    scope = PolicyScope(src=[(base, base + 2**20 - 1)], dst=[(dbase, dbase + 2**16 - 1)],
                        services={"tcp": [(1, 65535)], "udp": [(1, 65535)]}, rule_name="R")
    for seed in range(60):
        r = random.Random(seed)
        dense = [(base + r.randrange(2**20)) & ~0xFF for _ in range(r.randint(1, 5))]
        flows = [
            Flow("", "", (r.choice(dense) + r.randrange(256)) if r.random() < .7 else base + r.randrange(2**20),
                 dbase + (r.randrange(64) if r.random() < .5 else r.randrange(2**16)),
                 r.choice(["tcp", "udp"]),
                 r.choice([443, 80, 22, 1433, 53]) if r.random() < .6 else r.randrange(1, 65536), "")
            for _ in range(r.randint(1, 800))
        ]
        limits = Limits(class_c=r.random() < .5, max_objects=r.choice([2, 5, 20, 100]), max_split=r.randint(1, 6),
                        auto_widen=r.random() < .8, max_services=r.choice([1, 3, 60]))
        for c in build_candidates(flows, scope, DEFAULT_SERVICE_GROUPS, limits):
            for side in (c.sources, c.destinations):
                assert not _overlaps([x for lit in side for x in literal_to_ranges(lit)]), (seed, c.name, side)
            by_proto = {}
            for s in c.services:
                proto, _, port = s.partition("/")
                lo, _, hi = port.partition("-")
                by_proto.setdefault(proto, []).append((int(lo), int(hi or lo)))
            for proto, rs in by_proto.items():
                assert not _overlaps(rs), (seed, c.name, c.services)


def _icmp_flows():
    return [Flow("", "", ip("10.1.1.1"), ip("192.168.1.1"), "icmp", 0, "ping"),
            Flow("", "", ip("10.1.1.2"), ip("192.168.1.1"), "icmp", 0, "icmp"),
            _flow(sz="", dz="", port=443, app="ssl")]


def test_icmp_policy_paloalto_uses_apps_with_application_default():
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="Wide_Rule_A")
    cands = build_candidates(_icmp_flows(), scope, DEFAULT_SERVICE_GROUPS, Limits(class_c=False))
    icmp = [c for c in cands if c.name.endswith("_Icmp")]
    assert len(icmp) == 1
    c = icmp[0]
    assert c.services == ["application-default"] and c.applications == ["icmp", "ping"]
    assert c.sources == ["10.1.1.1-10.1.1.2"] or c.sources == ["10.1.1.1", "10.1.1.2"]
    vr = verify(cands, _icmp_flows(), scope)
    assert vr.missing == [] and vr.over == []


def test_icmp_policy_ngf_uses_icmp_service():
    cands = build_candidates(_icmp_flows(), SCOPE_NGF, DEFAULT_SERVICE_GROUPS, Limits(class_c=False), "ngf")
    c = next(c for c in cands if c.name.endswith("_Icmp"))
    assert c.services == ["icmp"]
    vr = verify(cands, _icmp_flows(), SCOPE_NGF)
    assert vr.missing == [] and vr.over == []


def test_icmp_custom_group_name_code():
    groups = DEFAULT_SERVICE_GROUPS[:1] + [
        {"name": "핑", "code": "Ping", "services": ["icmp"], "applications": ["ping"]}]
    scope = PolicyScope(src=[FULL], dst=[FULL], service_any=True, rule_name="Wide_Rule_A")
    c = next(c for c in build_candidates(_icmp_flows()[:1], scope, groups, Limits(class_c=False)))
    assert c.name == "Wide_Rule_A_Analysis_Ping" and c.group == "핑" and c.applications == ["ping"]


def test_icmp_service_over_when_policy_lacks_icmp():
    c = Candidate(name="X_Icmp", group="ICMP", from_zone="", to_zone="", sources=["10.1.1.1"],
                  destinations=["192.168.1.1"], services=["icmp"], applications=["any"], flow_count=1,
                  src_before=1, dst_before=1, widened=False, base_policy="R")
    scope = PolicyScope(src=[FULL], dst=[FULL], services={"tcp": [(1, 65535)]}, rule_name="R")
    assert verify([c], [], scope).over
    pa = Candidate(**{**c.__dict__, "services": ["application-default"], "applications": ["ping"]})
    assert verify([pa], [], scope).over
