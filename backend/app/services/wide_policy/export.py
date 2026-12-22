"""분석정책 내보내기: 편집모드 붙여넣기 텍스트와 엑셀."""
import io
import math
import re
import warnings

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from app.core.excel_safe import excel_safe
from app.services.wide_policy.ipnum import int_to_ip, literal_to_ranges
from app.services.wide_policy.types import Candidate, Flow, PolicyScope, VerifyResult

PASTE_HEADER = [
    "정책명", "액션", "비활성화", "출발지존", "출발지", "사용자", "목적지존", "목적지",
    "서비스", "애플리케이션", "설명", "log_end", "log_setting",
]
MAX_SHEET_ROWS = 1_048_000
# 엑셀 '분석정책' 시트에 남길 붙여넣기 열: 정책명·출발지존·출발지·목적지존·목적지·서비스·애플리케이션
_POLICY_COLS = (0, 3, 4, 6, 7, 8, 9)


def _description(c: Candidate, log_period: str) -> str:
    log = f" / 로그 {log_period}" if log_period else ""
    split = f" / 분할 {c.part}/{c.parts}" if c.parts > 1 else ""
    return f"분석정책 / 기준정책: {c.base_policy} / 서비스: {c.group}{log}{split} / 통신 {c.flow_count}건"


def _stage(prefix: int) -> str:
    return "단일 IP" if prefix == 32 else f"최대 /{prefix}"


_SVC_LITERAL = re.compile(r"^(tcp|udp)/(\d+)(?:-(\d+))?$", re.I)


def _reuse_service(literal: str, names: dict[tuple[str, int, int], str]) -> str:
    """tcp/udp 리터럴과 프로토콜·포트 범위가 똑같은 장비 서비스 객체가 있으면 그 이름을 쓴다."""
    m = _SVC_LITERAL.match(literal)
    if not m:
        return literal
    lo = int(m.group(2))
    return names.get((m.group(1).lower(), lo, int(m.group(3) or lo)), literal)


def paste_rows(candidates: list[Candidate], scope: PolicyScope, log_period: str,
               service_names: dict[tuple[str, int, int], str] | None = None) -> list[list[str]]:
    """정책마다 첫 행에 정책 정보를 쓰고, 출발지·목적지·서비스·애플리케이션은 한 행에 하나씩 쓴다.

    한 칸에 값이 몰려 엑셀에서 잘리거나 빠지는 일을 막는다. 둘째 행부터는 정책명이 비어 있어
    편집모드 붙여넣기가 앞 정책에 이어 붙인다. service_names가 있으면 같은 값의 기존 서비스 객체를 재활용한다.
    """
    rows: list[list[str]] = []
    for c in candidates:
        src, dst, app = c.sources, c.destinations, c.applications
        svc = [_reuse_service(s, service_names) for s in c.services] if service_names else c.services
        for i in range(max(len(src), len(dst), len(svc), len(app), 1)):
            pick = lambda vs: vs[i] if i < len(vs) else ""  # noqa: E731
            if i == 0:
                rows.append([
                    c.name, "allow", "", c.from_zone, pick(src), scope.user, c.to_zone,
                    pick(dst), pick(svc), pick(app), _description(c, log_period),
                    "yes", scope.log_setting,
                ])
            else:
                rows.append(["", "", "", "", pick(src), "", "", pick(dst), pick(svc), pick(app), "", "", ""])
    return rows


def paste_text(rows: list[list[str]]) -> str:
    return "\n".join("\t".join(r) for r in [PASTE_HEADER, *rows])


MODIFICATION_HEADER = ["정책명", "추가 출발지", "통신 건수"]


def modification_rows(modifications: list[dict]) -> list[list]:
    """증분 분석 수정안: 추가할 출발지 객체 하나당 한 행(정책명은 매 행에 적어 필터하기 쉽게)."""
    return [[m["policy"], src, m["flow_count"]] for m in modifications for src in m["add_sources"]]


def modification_text(modifications: list[dict]) -> str:
    return "\n".join("\t".join(map(str, r)) for r in [MODIFICATION_HEADER, *modification_rows(modifications)])


def _cell(ws, v):
    v = excel_safe(v)
    if isinstance(v, str):
        # 수식으로 해석되지 않도록 항상 문자열 셀로 쓴다(값은 그대로).
        cell = WriteOnlyCell(ws, value=v)
        cell.data_type = "s"
        return cell
    return v


_HEADER_FONT = Font(bold=True, color="FFFFFF")
_HEADER_FILL = PatternFill("solid", fgColor="305496")
_SECTION_FILL = PatternFill("solid", fgColor="D9E1F2")
_TITLE_FONT = Font(bold=True, size=14)
_BAND_FILLS = (PatternFill("solid", fgColor="FFFFFF"), PatternFill("solid", fgColor="EAF1FB"))  # 정책별로 번갈아
_WIDTH_SAMPLE = 500


def _styled(ws, v, font=None, fill=None, number_format=None):
    cell = WriteOnlyCell(ws, value=v)
    if isinstance(v, str):
        cell.data_type = "s"
    if font:
        cell.font = font
    if fill:
        cell.fill = fill
    if number_format:
        cell.number_format = number_format
    return cell


def _header(ws, values: list) -> list:
    return [_styled(ws, excel_safe(h), _HEADER_FONT, _HEADER_FILL) for h in values]


def _display_width(v) -> int:
    t = "" if v is None else str(v)
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in t)


def _set_widths(ws, rows: list[list], lo: int = 8, hi: int = 60) -> None:
    widths: dict[int, int] = {}
    for row in rows[:_WIDTH_SAMPLE]:
        for i, v in enumerate(row):
            widths[i] = max(widths.get(i, 0), _display_width(v))
    for i, w in widths.items():
        ws.column_dimensions[get_column_letter(i + 1)].width = min(max(w + 2, lo), hi)


def _write_sheet(wb: Workbook, title: str, header: list[str], data: list[list],
                 table: str = "", fills: list | None = None) -> None:
    """머리글 강조·첫 행 고정·열 너비. table을 주면 엑셀 표(필터 포함)로, fills는 행별 배경색."""
    ws = wb.create_sheet(title)
    _set_widths(ws, [header, *data])
    ws.freeze_panes = "A2"
    shown = data[:MAX_SHEET_ROWS]
    last_col = get_column_letter(len(header))
    if table and shown:  # 데이터 행이 없으면 표를 만들 수 없다(엑셀 규칙)
        t = Table(displayName=table, ref=f"A1:{last_col}{len(shown) + 1}")
        t.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=False)
        # write-only 모드는 표 열을 직접 넣어야 한다(빠지면 엑셀이 파일을 복구하려 함). 머리글 셀과 같아야 함
        t._initialise_columns()
        for col, name in zip(t.tableColumns, header):
            col.name = excel_safe(name)
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="In write-only mode you must add table columns manually")
            ws.add_table(t)
    else:
        ws.auto_filter.ref = f"A1:{last_col}1"
    ws.append(_header(ws, header))
    for i, row in enumerate(shown):
        fill = fills[i] if fills else None
        if fill is None:
            ws.append([_cell(ws, v) for v in row])
        else:
            ws.append([_styled(ws, excel_safe(v), fill=fill) for v in row])
    if len(data) > MAX_SHEET_ROWS:
        ws.append([_cell(ws, f"이하 {len(data) - MAX_SHEET_ROWS}건 생략")])


def host_count(literals: list[str]) -> int:
    return sum(b - a + 1 for lit in literals for a, b in literal_to_ranges(lit))


def opened_pairs(c: Candidate) -> int:
    """정책이 여는 출발지×목적지 IP 쌍 수(포트 제외)."""
    return host_count(c.sources) * host_count(c.destinations)


def pct_text(ratio: float | None) -> str:
    """기존 대비 비율을 퍼센트로. 아주 작으면 유효숫자 2자리까지 소수점을 늘린다."""
    if ratio is None:
        return ""
    v = ratio * 100
    if v <= 0:
        return "0%"
    if v >= 1:
        return f"{v:.2f}%"
    digits = min(-math.floor(math.log10(v)) + 1, 12)
    text = f"{v:.{digits}f}"
    return f"{text}%" if float(text) > 0 else "0.000000000001% 미만"


def _write_report(wb: Workbook, report: dict, candidates: list[Candidate]) -> None:
    """보고용 한 장: 기존 광대역 정책 대비 비율, 로그·검증 숫자, 분석정책 목록(정책별 요약)."""
    base, after, cov = report["base"], report["after"], report["coverage"]
    ws = wb.create_sheet("결과 요약")
    header = ["분석정책명", "서비스구분", "통신 수", "출발지 수", "목적지 수", "서비스", "축약", "분할", "비고"]
    policy_rows = [
        [c.name, c.group, c.flow_count, len(c.sources), len(c.destinations), ", ".join(c.services),
         _stage(c.prefix), f"{c.part}/{c.parts}",
         ", ".join(t for t, on in (("객체 한도 초과", c.over_limit), ("서비스 넓힘", c.services_widened)) if on)]
        for c in candidates
    ]
    _set_widths(ws, [["기존 대비 열리는 범위", "기존 광대역 정책", "분석정책"], *report["facts"], header, *policy_rows])
    ws.column_dimensions["A"].width = max(ws.column_dimensions["A"].width or 0, 26)

    def section(title: str, cols: list[str]) -> None:
        ws.append([])
        ws.append([_styled(ws, title, Font(bold=True), _SECTION_FILL)])
        ws.append(_header(ws, cols))

    def row(values: list) -> None:
        ws.append([_styled(ws, excel_safe(v), number_format="#,##0" if isinstance(v, int) else None) for v in values])

    ws.append([_styled(ws, excel_safe(f"광대역 정책 대체 결과 요약 — 기준정책 {base['rule_name']}"), _TITLE_FONT)])
    section("기존 광대역 정책 대비", ["항목", "기존 광대역 정책", "분석정책"])
    row(["정책 수", 1, after["policies"]])
    row(["서비스", base["services"] or "-", f"{after['services']}개"])
    row(["열리는 출발지 IP", "100%", pct_text(cov["src"])])
    row(["열리는 목적지 IP", "100%", pct_text(cov["dst"])])
    row(["열리는 출발지×목적지 쌍", "100%", pct_text(cov["pairs"])])
    section("로그·검증", ["항목", "값"])
    for fact in report["facts"]:
        row(fact)
    section("분석정책 목록", header)
    for r in policy_rows:
        row(r)


def _flow_cells(f: Flow) -> list:
    return [int_to_ip(f.src_ip), int_to_ip(f.dst_ip), f.protocol, f.dst_port, f.application]


def build_excel(
    rows: list[list[str]],
    candidates: list[Candidate],
    out_of_scope: list[tuple[Flow, str]],
    other_protocol: list[Flow],
    verify: VerifyResult,
    report: dict | None = None,
    modifications: list[dict] | None = None,
) -> bytes:
    wb = Workbook(write_only=True)
    if report is not None:
        _write_report(wb, report, candidates)

    # 분석정책: 꼭 필요한 열만, 정책이 바뀔 때마다 배경색을 번갈아 정책별로 구분한다
    policy, fills, band = [], [], 1
    for r in rows:
        if r[0]:
            band ^= 1
        policy.append([r[i] for i in _POLICY_COLS])
        fills.append(_BAND_FILLS[band])
    _write_sheet(wb, "분석정책", [PASTE_HEADER[i] for i in _POLICY_COLS], policy,
                 table="AnalysisPolicies", fills=fills)

    if modifications is not None:  # 증분 분석: 기존 생성정책에 출발지를 더하는 수정안
        _write_sheet(wb, "기존정책 수정안", MODIFICATION_HEADER, modification_rows(modifications))

    manual = [[*_flow_cells(f), reason] for f, reason in out_of_scope]
    manual += [[*_flow_cells(f), "tcp/udp 외 프로토콜"] for f in other_protocol]
    manual += [[*_flow_cells(f), "분석정책에 포함되지 않음(검증 실패)"] for f in verify.missing]
    if manual or verify.over:
        over_block = []
        if verify.over:
            over_block = [[], ["과허용 검증 실패"], ["분석정책명", "사유"]] + [[n, r] for n, r in verify.over]
        _write_sheet(wb, "범위 밖·수동 확인", ["출발지", "목적지", "프로토콜", "포트", "애플리케이션", "사유"],
                     manual + over_block)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
