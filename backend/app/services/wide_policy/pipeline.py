"""와이드 정책 분석 전체 실행: 범위 판정 → 후보 생성 → 검증 → 내보내기."""

from app.services.wide_policy.builder import build_candidates, group_key
from app.services.wide_policy.export import _description, build_excel, paste_rows, paste_text
from app.services.wide_policy.grouping import RANDOM_PORTS, make_classifier
from app.services.wide_policy.ngf_batch import ngf_summary
from app.services.wide_policy.scope import out_of_scope_reason
from app.services.wide_policy.types import DedupResult, Flow, Limits, PolicyScope
from app.services.wide_policy.verify import verify

MAX_MISSING_EXAMPLES = 50
MAX_OUT_OF_SCOPE_EXAMPLES = 200
FTP_DATA_REASON = "FTP 데이터 통신(제외)"


def _split_ftp_data(flows: list[Flow], groups: list[dict]) -> tuple[list[Flow], list[Flow]]:
    """같은 출발지→목적지에 tcp/21이 있으면, 앱이 ftp인 랜덤 포트 통신(FTP 데이터 채널)을 뺀다."""
    ftp_pairs = {(f.src_ip, f.dst_ip) for f in flows if f.protocol == "tcp" and f.dst_port == 21}
    if not ftp_pairs:
        return flows, []
    classify = make_classifier(groups, False)
    kept: list[Flow] = []
    dropped: list[Flow] = []
    for f in flows:
        if ((f.application or "").lower() == "ftp" and f.protocol == "tcp"
                and (f.src_ip, f.dst_ip) in ftp_pairs and classify(f) == RANDOM_PORTS):
            dropped.append(f)
        else:
            kept.append(f)
    return kept, dropped


def run_pipeline(
    dedup: DedupResult,
    scope: PolicyScope,
    groups: list[dict],
    limits: Limits,
    log_period: str,
    vendor: str = "paloalto",
) -> tuple[dict, bytes]:
    """화면용 결과 JSON과 엑셀 bytes를 돌려준다."""
    in_scope: list[Flow] = []
    out_of_scope: list[tuple[Flow, str]] = []
    for f in dedup.flows:
        reason = out_of_scope_reason(f, scope)
        if reason is None:
            in_scope.append(f)
        else:
            out_of_scope.append((f, reason))
    ftp_data: list[Flow] = []
    if not scope.app_default:
        in_scope, ftp_data = _split_ftp_data(in_scope, groups)
        out_of_scope.extend((f, FTP_DATA_REASON) for f in ftp_data)

    if not log_period and dedup.time_min:
        log_period = f"{dedup.time_min[:10]}~{(dedup.time_max or dedup.time_min)[:10]}"

    candidates = build_candidates(in_scope, scope, groups, limits, vendor)
    vr = verify(candidates, in_scope, scope)
    rows = paste_rows(candidates, scope, log_period)
    xlsx = build_excel(rows, candidates, in_scope, vr.assignments, out_of_scope, dedup.other_protocol, vr)

    zones_present = any(f.src_zone or f.dst_zone for f in dedup.flows)
    result = {
        "summary": {
            "total_rows": dedup.total_rows,
            "unique_flows": len(dedup.flows),
            "in_scope": len(in_scope),
            "out_of_scope": len(out_of_scope),
            "ftp_data_excluded": len(ftp_data),
            "other_protocol": len(dedup.other_protocol),
            "bad_rows": dedup.bad_rows,
            "time_min": dedup.time_min,
            "time_max": dedup.time_max,
            "policy_count": len(candidates),
            "object_count_before": sum(c.src_before + c.dst_before for c in candidates),
            "object_count_after": sum(len(c.sources) + len(c.destinations) for c in candidates),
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
             "description": _description(c, log_period)}
            for c in candidates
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
    if (vendor or "").lower() == "ngf":
        result["ngf"] = ngf_summary(result["candidates"])
    return result, xlsx
