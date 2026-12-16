"""붙여넣기 텍스트·엑셀 내보내기."""
import io
from dataclasses import replace

import openpyxl

from app.services.wide_policy import export
from app.services.wide_policy.export import (
    PASTE_HEADER,
    build_excel,
    paste_rows,
    paste_text,
)
from app.services.wide_policy.ipnum import ip_to_int
from app.services.wide_policy.types import Candidate, Flow, PolicyScope, VerifyResult

C1 = Candidate(
    name="분석_웹_1", group="웹", from_zone="in", to_zone="out",
    sources=["10.0.0.1", "10.0.0.2"], destinations=["20.0.0.1"],
    services=["tcp/80", "tcp/443"], applications=["web-browsing", "ssl"],
    flow_count=7, src_before=2, dst_before=1, widened=False, base_policy="Wide_Rule_A",
)
SCOPE = PolicyScope(rule_name="Wide_Rule_A", user="any", log_setting="default")
F1 = Flow("in", "out", ip_to_int("10.0.0.1"), ip_to_int("20.0.0.1"), "tcp", 80, "web-browsing")
F2 = Flow("in", "out", ip_to_int("10.0.0.9"), ip_to_int("20.0.0.9"), "icmp", 0, "")
F3 = Flow("in", "out", ip_to_int("10.0.0.3"), ip_to_int("20.0.0.3"), "tcp", 22, "ssh")
F4 = Flow("in", "out", ip_to_int("10.0.0.4"), ip_to_int("20.0.0.4"), "tcp", 23, "telnet")


def excel(**kw):
    args = dict(
        rows=paste_rows([C1], SCOPE, ""), candidates=[C1], flows=[F1],
        assignments=[C1.name], out_of_scope=[], other_protocol=[], verify=VerifyResult(),
    )
    args.update(kw)
    return openpyxl.load_workbook(io.BytesIO(build_excel(**args)))


def test_header_matches_edit_mode_parser():
    assert paste_text(paste_rows([C1], SCOPE, "")).split("\n")[0].split("\t") == PASTE_HEADER


def test_first_row_columns():
    r = paste_rows([C1], SCOPE, "")[0]
    assert r == [
        "분석_웹_1", "allow", "", "in", "10.0.0.1", "any", "out", "20.0.0.1",
        "tcp/80", "web-browsing", "분석정책 / 기준정책: Wide_Rule_A / 서비스: 웹 / 통신 7건",
        "yes", "default",
    ]


def test_paste_text_no_trailing_newline():
    t = paste_text(paste_rows([C1], SCOPE, ""))
    assert not t.endswith("\n") and len(t.split("\n")) == 3  # 헤더 + 객체 2행


def test_one_object_per_row():
    c = replace(C1, sources=["10.0.0.1", "10.0.0.2", "10.0.0.3"], destinations=["20.0.0.1"],
                services=["tcp/80", "tcp/443"], applications=["ssl", "web-browsing"])
    rows = paste_rows([c], SCOPE, "")
    assert [r[0] for r in rows] == [c.name, "", ""]
    assert [r[4] for r in rows] == ["10.0.0.1", "10.0.0.2", "10.0.0.3"]
    assert [r[7] for r in rows] == ["20.0.0.1", "", ""]
    assert [r[8] for r in rows] == ["tcp/80", "tcp/443", ""]
    assert [r[9] for r in rows] == ["ssl", "web-browsing", ""]
    for r in rows[1:]:
        assert len(r) == 13
        for i in (0, 1, 2, 3, 5, 6, 10, 11, 12):
            assert r[i] == ""
    assert all("," not in r[i] for r in rows for i in (4, 7, 8, 9))


def test_long_source_list_has_row_per_object():
    c = replace(C1, sources=[f"10.0.{i // 256}.{i % 256}" for i in range(1200)])
    rows = paste_rows([c], SCOPE, "")
    assert len(rows) == 1200 and rows[0][0] == c.name
    assert [r[4] for r in rows] == c.sources


def test_description_includes_base_policy_service_period_count():
    d = paste_rows([C1], SCOPE, "2026-11-01~2026-11-30")[0][10]
    assert d == f"분석정책 / 기준정책: Wide_Rule_A / 서비스: 웹 / 로그 2026-11-01~2026-11-30 / 통신 {C1.flow_count}건"


def test_description_without_log_period():
    d = paste_rows([C1], SCOPE, "")[0][10]
    assert d == "분석정책 / 기준정책: Wide_Rule_A / 서비스: 웹 / 통신 7건"


POLICY_SHEET_HEADER = ["정책명", "출발지존", "출발지", "목적지존", "목적지", "서비스", "애플리케이션"]


def test_excel_policy_sheet_has_only_essential_columns():
    ws = excel()["분석정책"]
    assert [c.value for c in ws[1]] == POLICY_SHEET_HEADER
    assert [c.value for c in ws[2]] == ["분석_웹_1", "in", "10.0.0.1", "out", "20.0.0.1", "tcp/80", "web-browsing"]
    assert [c.value for c in ws[3]][2] == "10.0.0.2"


def test_excel_policy_rows_band_per_policy_and_table_format():
    c2 = replace(C1, name="분석_웹_2")
    ws = excel(rows=paste_rows([C1, c2], SCOPE, ""), candidates=[C1, c2])["분석정책"]
    fills = [ws.cell(row=r, column=1).fill.fgColor.rgb for r in range(2, ws.max_row + 1)]
    names = [ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)]
    first, second = names.index("분석_웹_1"), names.index("분석_웹_2")
    assert len(set(fills[first:second])) == 1 and fills[first] != fills[second]  # 정책 단위로 번갈아 색
    table = ws.tables[list(ws.tables)[0]]
    assert table.ref == f"A1:G{ws.max_row}"
    assert [c.name for c in table.tableColumns] == POLICY_SHEET_HEADER


def test_excel_sheets_without_out_of_scope():
    assert excel().sheetnames == ["분석정책", "통신-정책 대응"]
    m = [[c.value for c in r] for r in excel()["통신-정책 대응"].iter_rows()]
    assert m[0] == ["출발지", "목적지", "프로토콜", "포트", "애플리케이션", "분석정책명"]
    assert m[1] == ["10.0.0.1", "20.0.0.1", "tcp", 80, "web-browsing", "분석_웹_1"]


def test_description_with_split_part():
    c = replace(C1, part=1, parts=2)
    assert paste_rows([c], SCOPE, "1주")[0][10] == (
        "분석정책 / 기준정책: Wide_Rule_A / 서비스: 웹 / 로그 1주 / 분할 1/2 / 통신 7건")


def test_excel_out_of_scope_sheet():
    v = VerifyResult(missing=[F3], over=[("분석_웹_1", "기준정책 밖 허용")])
    wb = excel(out_of_scope=[(F4, "서비스 범위 밖")], other_protocol=[F2], verify=v)
    rows = [[c.value for c in r] for r in wb["범위 밖·수동 확인"].iter_rows()]
    assert rows[0] == ["출발지", "목적지", "프로토콜", "포트", "애플리케이션", "사유"]
    assert rows[1][-1] == "서비스 범위 밖" and rows[1][0] == "10.0.0.4"
    assert rows[2][-1] == "tcp/udp 외 프로토콜"
    assert rows[3][-1] == "분석정책에 포함되지 않음(검증 실패)"
    flat = [c for r in rows[4:] for c in r if c]
    assert "과허용 검증 실패" in flat and "분석정책명" in flat
    assert ["분석_웹_1", "기준정책 밖 허용"] == [c for c in rows[-1] if c]


def test_excel_truncates_over_cap(monkeypatch):
    monkeypatch.setattr(export, "MAX_SHEET_ROWS", 3)
    flows = [F1._replace(dst_port=p) for p in range(1, 11)]
    ws = excel(flows=flows, assignments=[C1.name] * 10)["통신-정책 대응"]
    rows = [[c.value for c in r] for r in ws.iter_rows()]
    assert len(rows) == 1 + 3 + 1
    assert rows[-1][0] == "이하 7건 생략"


def test_excel_illegal_chars_sanitized():
    c = replace(C1, name="a\x01b")
    excel(rows=paste_rows([c], SCOPE, ""), candidates=[c])


def test_excel_text_cells_are_never_formulas():
    f = F1._replace(application="=1+1")
    scope = PolicyScope(rule_name="Wide_Rule_A", user="@SUM(A1)", log_setting="default")
    wb = excel(rows=paste_rows([C1], scope, ""), flows=[f])
    app = wb["통신-정책 대응"].cell(row=2, column=5)
    assert (app.value, app.data_type) == ("=1+1", "s")
    c = replace(C1, applications=["@SUM(A1)"])
    cell = excel(rows=paste_rows([c], scope, ""), candidates=[c])["분석정책"].cell(row=2, column=7)
    assert (cell.value, cell.data_type) == ("@SUM(A1)", "s")


def test_excel_report_sheet_first_when_report_given():
    report = {
        "base": {"rule_name": "Wide_Rule_A", "services": "any"},
        "after": {"policies": 1, "services": 2},
        "coverage": {"src": 2 / 256, "dst": 1 / 256, "pairs": 2 / 65536},
        "facts": [["고유 통신", 7], ["누락", 0]],
    }
    over = replace(C1, over_limit=True, services_widened=True)
    wb = excel(report=report, rows=paste_rows([over], SCOPE, ""), candidates=[over])
    assert wb.sheetnames == ["결과 요약", "분석정책", "통신-정책 대응"]
    rows = [[c for c in r if c is not None] for r in wb["결과 요약"].iter_rows(values_only=True)]
    assert ["열리는 출발지×목적지 쌍", "100%", "0.0031%"] in rows
    assert ["열리는 출발지 IP", "100%", "0.78%"] in rows
    assert ["고유 통신", 7] in rows
    header = ["분석정책명", "서비스구분", "통신 수", "출발지 수", "목적지 수", "서비스", "축약", "분할", "비고"]
    assert header in rows
    assert rows[rows.index(header) + 1] == ["분석_웹_1", "웹", 7, 2, 1, "tcp/80, tcp/443", "최대 /24", "1/1",
                                            "객체 한도 초과, 서비스 넓힘"]


def test_pct_text():
    assert export.pct_text(None) == "" and export.pct_text(0) == "0%"
    assert export.pct_text(0.5) == "50.00%" and export.pct_text(0.0001234) == "0.012%"
    assert export.pct_text(4 / 2**48) == "0.000000000001%"
    assert export.pct_text(1e-30) == "0.000000000001% 미만"


def test_excel_data_sheets_styled_header_and_frozen():
    wb = excel()
    ws = wb["분석정책"]
    assert ws.freeze_panes == "A2" and ws["A1"].font.b is True and ws.tables
    assert ws.column_dimensions["A"].width >= 8


def test_excel_empty_data_sheet_has_no_table():
    ws = excel(rows=[], candidates=[], flows=[], assignments=[])["분석정책"]
    assert not ws.tables and ws.max_row == 1


def test_paste_rows_reuse_existing_service_objects():
    c = Candidate(**{**C1.__dict__, "services": ["tcp/80", "tcp/443", "tcp/41000-45000", "udp/53"]})
    names = {("tcp", 443, 443): "HTTPS", ("tcp", 41000, 45000): "APP_RANGE"}
    svc = [r[8] for r in paste_rows([c], SCOPE, "", names)]
    assert svc == ["tcp/80", "HTTPS", "APP_RANGE", "udp/53"]


def test_paste_rows_keep_non_literal_services():
    c = Candidate(**{**C1.__dict__, "services": ["any"]})
    assert paste_rows([c], SCOPE, "", {("tcp", 0, 65535): "ALL"})[0][8] == "any"
