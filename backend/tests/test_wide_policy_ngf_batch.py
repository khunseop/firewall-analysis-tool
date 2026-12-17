"""NGF 그룹·정책 배치파일 생성."""
import io

import pytest
from openpyxl import load_workbook

from app.services.wide_policy.ngf_batch import (
    GROUP_HEADER,
    build_group_xlsx,
    build_policy_xlsx,
    ngf_summary,
    plan,
    zone_code,
)


def _cand(name="R_Analysis_Web", src=None, dst=None, svc=None, fz="INT", tz="EXT", desc="설명"):
    return {
        "name": name, "from_zone": fz, "to_zone": tz,
        "sources": src if src is not None else ["10.1.1.1"],
        "destinations": dst if dst is not None else ["20.1.1.0/24"],
        "services": svc if svc is not None else ["tcp/443"],
        "description": desc,
    }


def _ips(n):
    return [f"10.0.{i // 250}.{i % 250 + 1}" for i in range(n)]


def _rows(xlsx: bytes):
    ws = load_workbook(io.BytesIO(xlsx)).active
    return ws, [[c.value for c in r] for r in ws.iter_rows()]


def test_zone_code():
    assert [zone_code(z) for z in ("INT", "EXT", "DMZ", "ANY", "2", "", "XX")] == [1, 2, 3, 5, 2, None, None]


def test_sixty_objects_stay_literal_sixty_one_become_group():
    r60, r61 = plan([_cand(name="A", src=_ips(60)), _cand(name="B", src=_ips(61), dst=_ips(61))])
    assert r60.src_group is None and r60.dst_group is None
    assert r61.src_group == "B_SRC" and r61.dst_group == "B_DST"


def test_long_group_names_cut_to_48_and_stay_unique():
    a, b = "X" * 60 + "_1", "X" * 60 + "_2"
    rules = plan([_cand(name=a, src=_ips(61)), _cand(name=b, src=_ips(61))])
    names = [r.src_group for r in rules]
    assert all(len(n) <= 48 and n.endswith("_SRC") for n in names)
    assert len(set(names)) == 2


def test_summary_counts_groups_zone_and_service_over():
    s = ngf_summary([_cand(src=_ips(61)), _cand(name="Z", fz=""), _cand(name="S", svc=[f"tcp/{p}" for p in range(1, 62)])])
    assert s == {"group_count": 1, "zone_missing": True, "service_over": ["S"], "errors": [], "warnings": []}


def test_group_xlsx_rows():
    ws, rows = _rows(build_group_xlsx([_cand(name="B", src=_ips(60) + ["10.9.0.0/24"])]))
    assert rows[0] == GROUP_HEADER
    body = rows[1:]
    assert len(body) == 61
    assert body[0][:7] == [1, "B_SRC", "B 출발지", "H", "10.0.0.1_IH", None, "10.0.0.1"]
    assert body[-1][3:7] == ["N", "10.9.0.0_24_IN", None, "10.9.0.0/24"]
    assert all(r[0] == 1 and r[1] == "B_SRC" for r in body)


def test_group_xlsx_without_groups_raises():
    with pytest.raises(ValueError):
        build_group_xlsx([_cand()])


def test_policy_xlsx_header_merges_and_rows():
    cands = [
        _cand(name="P1", src=["10.1.1.1", "10.1.1.2-10.1.1.9"], dst=["20.1.1.0/24"], svc=["tcp/443", "udp/1024-65535"]),
        _cand(name="P2", src=_ips(61), dst=["30.1.1.1"], fz="DMZ", tz="ANY"),
    ]
    ws, rows = _rows(build_policy_xlsx(cands, comment="CHG-123"))
    top, sub = rows[0], rows[1]
    assert top[0] == "Rule Number" and top[5] == "From" and sub[5] == "Zone"
    merged = {str(m) for m in ws.merged_cells.ranges}
    assert "A1:A2" in merged and "F1:L1" in merged
    col = {(top_name, sub_name): i for i, (top_name, sub_name) in enumerate(_header_pairs(top, sub))}
    body = rows[2:]
    p1, p2 = [r for r in body if r[0] == 1], [r for r in body if r[0] == 2]
    assert len(p1) == 2 and len(p2) == 1
    first = p1[0]
    assert [first[col[(k, None)]] for k in ("Rule Group", "Rule Name", "Enable", "Action")] == ["default", "P1", 1, "ALLOW"]
    assert [first[col[(k, None)]] for k in ("Comment", "Bidirection", "Log", "TCP Flag")] == ["CHG-123", 0, 1, 0]
    assert first[col[("From", "Zone")]] == 1 and first[col[("From", "Type(H/N/D)")]] == "H"
    assert first[col[("From", "IP, Domain")]] == "10.1.1.1"
    assert first[col[("To", "Zone")]] == 2 and first[col[("To", "Type(H/N/D)")]] == "N"
    assert first[col[("Service", "Protocol")]] == "TCP" and first[col[("Service", "Service Port")]] == "443"
    assert first[col[("Service", "Service OBJ Name")]] == "TCP_443"
    second = p1[1]
    assert second[col[("Rule Name", None)]] is None
    assert second[col[("From", "Type(H/N/D)")]] == "N" and second[col[("From", "IP, Domain")]] == "10.1.1.2-10.1.1.9"
    assert second[col[("To", "Zone")]] is None and second[col[("To", "IP, Domain")]] is None
    assert second[col[("Service", "Protocol")]] == "UDP" and second[col[("Service", "Service Port")]] == "1024-65535"
    assert second[col[("Service", "Service OBJ Name")]] == "UDP_1024-65535"
    g = p2[0]
    assert g[col[("From", "Group OBJ Name")]] == "P2_SRC" and g[col[("From", "IP, Domain")]] is None
    assert g[col[("From", "Zone")]] == 3 and g[col[("To", "Zone")]] == 5


def test_policy_xlsx_missing_zone_raises():
    with pytest.raises(ValueError):
        build_policy_xlsx([_cand(tz="")])


def _header_pairs(top, sub):
    out, cur = [], None
    for t, s in zip(top, sub):
        if s is None:
            out.append((t, None))
            cur = None
        else:
            cur = t or cur
            out.append((cur, s))
    return out


def test_formula_like_text_stays_text():
    ws, rows = _rows(build_policy_xlsx([_cand(name="=HYPERLINK(1)")], comment="=1+1"))
    assert rows[2][2] == "=HYPERLINK(1)" and ws.cell(3, 3).data_type == "s"


def test_policy_xlsx_inline_groups_repeat_group_name_with_members():
    cands = [_cand(name="G", src=_ips(60) + ["10.9.0.0/24"], dst=["30.1.1.1"], fz="INT", tz="EXT")]
    ws, rows = _rows(build_policy_xlsx(cands, inline_groups=True))
    col = {k: i for i, k in enumerate(_header_pairs(rows[0], rows[1]))}
    body = rows[2:]
    assert len(body) == 61 and all(r[0] == 1 for r in body)
    assert all(r[col[("From", "Group OBJ Name")]] == "G_SRC" for r in body)
    assert all(r[col[("From", "Zone")]] == 1 for r in body)
    first, last = body[0], body[-1]
    assert [first[col[("From", k)]] for k in ("Type(H/N/D)", "Host, Network, Domain OBJ Name", "IP, Domain")] == [
        "H", "10.0.0.1_IH", "10.0.0.1"]
    assert [last[col[("From", k)]] for k in ("Type(H/N/D)", "Host, Network, Domain OBJ Name", "IP, Domain")] == [
        "N", "10.9.0.0_24_IN", "10.9.0.0/24"]
    # 그룹이 아닌 목적지는 기존처럼 IP만, 이름은 비움
    assert first[col[("To", "IP, Domain")]] == "30.1.1.1" and first[col[("To", "Host, Network, Domain OBJ Name")]] is None
    assert last[col[("To", "IP, Domain")]] is None


def test_policy_xlsx_default_keeps_group_name_only_once():
    cands = [_cand(name="G", src=_ips(61))]
    _, rows = _rows(build_policy_xlsx(cands))
    assert len(rows[2:]) == 1


def test_policy_xlsx_comment_not_auto_filled():
    _, rows = _rows(build_policy_xlsx([_cand(desc="자동 설명")]))
    comment_col = rows[0].index("Comment")
    assert rows[2][comment_col] is None


# ── 기존 객체 재활용 ─────────────────────────────

from app.services.wide_policy.ipnum import ip_to_int  # noqa: E402
from app.services.wide_policy.ngf_objects import ObjectIndex  # noqa: E402


def _index():
    idx = ObjectIndex()
    one = ip_to_int("10.1.1.1")
    idx.add_address("srv_web", "10.1.1.1", "INT", one, one)
    idx.add_address("a_web", "10.1.1.1", "INT", one, one)          # 같은 값 여럿 → 이름순 첫 번째
    idx.add_address("ext_web", "10.1.1.1", "EXT", one, one)        # 다른 존
    two = ip_to_int("10.1.1.2")
    idx.add_address("nozone", "10.1.1.2", None, two, two)          # 존 없음 → 재활용 안 함
    idx.add_address("net20", "20.1.1.0/24", "EXT", ip_to_int("20.1.1.0"), ip_to_int("20.1.1.255"))
    idx.add_address("10.1.1.3_IH", "10.9.9.9", "INT", ip_to_int("10.9.9.9"), ip_to_int("10.9.9.9"))  # 이름 충돌
    idx.groups = {"G_SRC", "grp_ops"}
    idx.add_service("https", "tcp", "443", 443, 443)
    idx.service_groups = {"svc_web"}
    return idx


def _col(rows):
    return {k: i for i, k in enumerate(_header_pairs(rows[0], rows[1]))}


def test_reuse_same_value_same_zone_first_name():
    c = _cand(name="R", src=["10.1.1.1", "10.1.1.2"], dst=["20.1.1.0/24"], svc=["tcp/443", "tcp/8443"])
    _, rows = _rows(build_policy_xlsx([c], index=_index()))
    col, body = _col(rows), rows[2:]
    assert [r[col[("From", "Host, Network, Domain OBJ Name")]] for r in body] == ["a_web", None]
    assert body[0][col[("To", "Host, Network, Domain OBJ Name")]] == "net20"
    assert [r[col[("Service", "Service OBJ Name")]] for r in body] == ["https", "TCP_8443"]


def test_reuse_in_new_group_members_and_group_name_avoids_existing():
    c = _cand(name="G", src=["10.1.1.1"] + _ips(60), fz="INT")
    idx = _index()
    _, rows = _rows(build_group_xlsx([c], index=idx))
    body = rows[1:]
    assert {r[1] for r in body} == {"G_2_SRC"}
    assert body[0][4] == "a_web"


def test_existing_object_and_group_names_as_tokens():
    c = _cand(name="T", src=["srv_web", "grp_ops", "10.5.5.5"], svc=["https", "svc_web"])
    _, rows = _rows(build_policy_xlsx([c], index=_index()))
    col, body = _col(rows), rows[2:]
    src = [(r[col[("From", "Group OBJ Name")]], r[col[("From", "Host, Network, Domain OBJ Name")]],
            r[col[("From", "IP, Domain")]]) for r in body]
    assert ("grp_ops", None, None) in src and (None, "srv_web", "10.1.1.1") in src
    assert (None, None, "10.5.5.5") in src
    svc = [(r[col[("Service", "Group OBJ Name")]], r[col[("Service", "Service OBJ Name")]]) for r in body]
    assert ("svc_web", None) in svc and (None, "https") in svc


def test_unknown_name_is_error_and_build_refuses():
    c = _cand(name="U", src=["no_such_obj"])
    s = ngf_summary([c], index=_index())
    assert any("no_such_obj" in e for e in s["errors"])
    with pytest.raises(ValueError):
        build_policy_xlsx([c], index=_index())


def test_new_name_clash_with_different_value_warns():
    c = _cand(name="W", src=["10.1.1.3"])
    s = ngf_summary([c], index=_index())
    assert any("10.1.1.3_IH" in w for w in s["warnings"])


def test_action_and_disabled_from_candidate():
    c = {**_cand(name="D"), "action": "deny", "disabled": True}
    _, rows = _rows(build_policy_xlsx([c]))
    col = _col(rows)
    assert rows[2][col[("Action", None)]] == "DENY" and rows[2][col[("Enable", None)]] == 0


def test_icmp_service_reuses_existing_icmp_object():
    idx = _index()
    idx.add_service("ICMP_ALL", "icmp", "", None, None)
    rule = plan([_cand(svc=["icmp"])], idx)[0]
    assert rule.services[0].name == "ICMP_ALL" and not rule.errors


def test_icmp_service_without_object_uses_icmp_protocol():
    rule = plan([_cand(svc=["icmp"])], _index())[0]
    e = rule.services[0]
    assert (e.name, e.protocol) == ("ICMP", "ICMP") and not rule.errors
