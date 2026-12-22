"""와이드 정책 분석 전체 실행: 범위 판정 → 후보 생성 → 검증 → 내보내기."""

from app.services.wide_policy.builder import build_candidates, group_key
from app.services.wide_policy.export import (
    _description, build_excel, modification_text, opened_pairs, paste_rows, paste_text,
)
from app.services.wide_policy.incremental import avoid_names, plan_increment
from app.services.wide_policy.grouping import OTHER_SERVICES, WELL_KNOWN_MAX, icmp_groups, make_classifier
from app.services.wide_policy.ipnum import literal_to_ranges, merge_ranges
from app.services.wide_policy.ngf_batch import ngf_summary
from app.services.wide_policy.scope import SERVICE_OUT_OF_SCOPE, out_of_scope_reason
from app.services.wide_policy.types import DedupResult, Flow, Limits, PolicyScope
from app.services.wide_policy.verify import verify

MAX_MISSING_EXAMPLES = 50
MAX_OUT_OF_SCOPE_EXAMPLES = 200
FTP_DATA_REASON = "FTP 데이터 통신(제외)"
FTP_DATA_GUESS_REASON = "FTP 데이터 추정(미식별 앱, 제외)"
UNIDENTIFIED_APPS = frozenset({"unknown-tcp", "insufficient-data", "incomplete"})


def _hosts(ranges) -> int:
    return sum(b - a + 1 for a, b in ranges)


def _union_hosts(literals: list[str]) -> int:
    return _hosts(merge_ranges([r for lit in literals for r in literal_to_ranges(lit)]))


def _ratio(part: int, whole: int):
    return part / whole if whole else None


def _base_services(scope: PolicyScope) -> str:
    if scope.service_tokens:
        return ", ".join(scope.service_tokens)
    return "application-default" if scope.app_default else ("any" if scope.service_any else "")


def _ftp_data_check(scope: PolicyScope, groups: list[dict], flows: list[Flow]):
    """원 정책 서비스에 tcp/21이 열려 있을 때 FTP 데이터 채널(기타 서비스, tcp 1024 초과)의 제외 사유를 돌려주는 함수.

    - 앱이 ftp면 FTP 데이터 통신.
    - 앱이 미식별(FTPS 등 ALG가 못 본 경우)이면, 같은 출발지→목적지에 ftp 제어 통신(tcp/21, 앱 ftp)이
      로그에 있을 때만 FTP 데이터로 추정한다(패시브 모드만 — 반대 방향은 보지 않음).
    """
    if scope.app_default:
        return None  # 앱 기준으로 묶으므로 해당 없음
    if not (scope.service_any or any(lo <= 21 <= hi for lo, hi in scope.services.get("tcp", []))):
        return None
    classify = make_classifier(groups, False)
    control_pairs = {(f.src_ip, f.dst_ip) for f in flows
                     if f.protocol == "tcp" and f.dst_port == 21 and (f.application or "").lower() == "ftp"}

    def check(f: Flow):
        if f.protocol != "tcp" or f.dst_port <= WELL_KNOWN_MAX or classify(f) != OTHER_SERVICES:
            return None
        app = (f.application or "").lower()
        if app == "ftp":
            return FTP_DATA_REASON
        if app in UNIDENTIFIED_APPS and (f.src_ip, f.dst_ip) in control_pairs:
            return FTP_DATA_GUESS_REASON
        return None

    return check


def run_pipeline(
    dedup: DedupResult,
    scope: PolicyScope,
    groups: list[dict],
    limits: Limits,
    log_period: str,
    vendor: str = "paloalto",
    service_names: dict[tuple[str, int, int], str] | None = None,
    existing: list[PolicyScope] | None = None,
) -> tuple[dict, bytes]:
    """화면용 결과 JSON과 엑셀 bytes를 돌려준다.

    existing(이전 분석으로 만들어 장비에 반영한 정책들)이 있으면 증분 분석: 이미 허용되는 통신은 빼고,
    서비스·목적지가 같은 기존 정책에는 출발지 추가 수정안을, 나머지로만 신규 정책을 만든다.

    service_names((프로토콜, 시작, 끝) → 장비 서비스 객체 이름)가 있으면 붙여넣기 양식에서 기존 객체를 재활용한다.
    """
    in_scope: list[Flow] = []
    out_of_scope: list[tuple[Flow, str]] = []
    # 묶음표의 ICMP 묶음에 적힌 앱으로 찍힌 ICMP는 분석정책 대상, 나머지 tcp/udp 외 프로토콜은 수동 확인
    icmp_apps = icmp_groups(groups)
    icmp: list[Flow] = []
    other_protocol: list[Flow] = []
    for f in dedup.other_protocol:
        (icmp if f.protocol == "icmp" and f.application.lower() in icmp_apps else other_protocol).append(f)
    flows = dedup.flows + icmp
    ftp_reason = _ftp_data_check(scope, groups, dedup.flows)
    ftp_counts = {FTP_DATA_REASON: 0, FTP_DATA_GUESS_REASON: 0}
    for f in flows:
        reason = out_of_scope_reason(f, scope)
        if ftp_reason and reason in (None, SERVICE_OUT_OF_SCOPE):
            ftp = ftp_reason(f)
            if ftp:
                reason = ftp
                ftp_counts[ftp] += 1
        if reason is None:
            in_scope.append(f)
        else:
            out_of_scope.append((f, reason))

    if not log_period and dedup.time_min:
        log_period = f"{dedup.time_min[:10]}~{(dedup.time_max or dedup.time_min)[:10]}"

    inc = plan_increment(in_scope, scope, existing, limits) if existing else None
    new_flows = inc.rest if inc else in_scope
    candidates = build_candidates(new_flows, scope, groups, limits, vendor)
    if existing:
        avoid_names(candidates, {s.rule_name for s in existing})
    vr = verify(candidates, new_flows, scope)
    rows = paste_rows(candidates, scope, log_period, service_names)
    base_src, base_dst = _hosts(scope.src), _hosts(scope.dst)
    base_pairs = base_src * base_dst
    policy_cov = [_ratio(opened_pairs(c), base_pairs) for c in candidates]
    # 기존 광대역 정책 대비 열리는 비율(출발지·목적지는 분석정책 전체 합집합, 쌍은 정책별 합)
    coverage = {
        "src": _ratio(_union_hosts([x for c in candidates for x in c.sources]), base_src),
        "dst": _ratio(_union_hosts([x for c in candidates for x in c.destinations]), base_dst),
        "pairs": _ratio(sum(opened_pairs(c) for c in candidates), base_pairs),
    }
    zones_present = any(f.src_zone or f.dst_zone for f in dedup.flows)
    result = {
        "summary": {
            "total_rows": dedup.total_rows,
            "unique_flows": len(flows),
            "in_scope": len(in_scope),
            "out_of_scope": len(out_of_scope),
            "ftp_data_excluded": ftp_counts[FTP_DATA_REASON],
            "ftp_data_guessed": ftp_counts[FTP_DATA_GUESS_REASON],
            "other_protocol": len(other_protocol),
            "bad_rows": dedup.bad_rows,
            "time_min": dedup.time_min,
            "time_max": dedup.time_max,
            "policy_count": len(candidates),
            "object_count_before": sum(c.src_before + c.dst_before for c in candidates),
            "object_count_after": sum(len(c.sources) + len(c.destinations) for c in candidates),
            "coverage": coverage,
        },
        "scope": {
            "rule_name": scope.rule_name,
            "unknown_tokens": list(scope.unknown_tokens),
            "app_default": scope.app_default,
            "applications": None if scope.applications is None else sorted(scope.applications),
            # 존 판정은 원 정책에 존 제한이 있고 로그에 존 값이 있을 때만 실제로 이루어진다
            "zones_checked": zones_present and (scope.from_zones is not None or scope.to_zones is not None),
        },
        "candidates": [
            {**c.to_dict(), "key": group_key(c.group, c.from_zone, c.to_zone),
             "description": _description(c, log_period), "coverage": r}
            for c, r in zip(candidates, policy_cov)
        ],
        "verify": {
            "missing_count": len(vr.missing),
            "over": [list(o) for o in vr.over],
            "missing_examples": [f.to_dict() for f in vr.missing[:MAX_MISSING_EXAMPLES]],
        },
        "out_of_scope_examples": [
            [f.to_dict(), reason] for f, reason in out_of_scope[:MAX_OUT_OF_SCOPE_EXAMPLES]
        ],
        "paste_text": paste_text(rows),
    }
    if inc is not None:
        result["incremental"] = {
            "existing": [s.rule_name for s in existing],
            "covered": len(inc.covered),
            "modified_flows": sum(m["flow_count"] for m in inc.modifications),
            "new_flows": len(inc.rest),
            "modifications": inc.modifications,
            "paste_text": modification_text(inc.modifications),
        }
    if (vendor or "").lower() == "ngf":
        result["ngf"] = ngf_summary(result["candidates"])

    sm = result["summary"]
    report = {
        "base": {"rule_name": scope.rule_name, "services": _base_services(scope)},
        "after": {"policies": len(candidates), "services": len({x for c in candidates for x in c.services})},
        "coverage": coverage,
        "facts": [
            ["로그 기간", log_period or "-"],
            ["원본 줄", sm["total_rows"]],
            ["고유 통신", sm["unique_flows"]],
            ["분석정책에 반영", sm["in_scope"]],
            ["범위 밖·제외", sm["out_of_scope"]],
            ["  그중 FTP 데이터(제외/추정)", f"{sm['ftp_data_excluded']} / {sm['ftp_data_guessed']}"],
            ["tcp/udp 외", sm["other_protocol"]],
            *([["증분: 기존 생성정책으로 이미 허용", len(inc.covered)],
               ["증분: 기존 정책 수정(출발지 추가)", f"{len(inc.modifications)}개 정책 / 통신 {result['incremental']['modified_flows']}"],
               ["증분: 신규 정책 대상 통신", len(inc.rest)]] if inc is not None else []),
            ["검증: 누락", len(vr.missing)],
            ["검증: 과허용", len(vr.over)],
        ],
    }
    xlsx = build_excel(rows, candidates, out_of_scope, other_protocol, vr, report,
                       modifications=inc.modifications if inc is not None else None)
    return result, xlsx
