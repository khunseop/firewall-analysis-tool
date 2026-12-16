"""분석정책 내보내기: 편집모드 붙여넣기 텍스트와 엑셀."""
import io
import math

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.excel_safe import excel_safe
from app.services.wide_policy.ipnum import int_to_ip, literal_to_ranges
from app.services.wide_policy.types import Candidate, Flow, PolicyScope, VerifyResult

PASTE_HEADER = [
    "정책명", "액션", "비활성화", "출발지존", "출발지", "사용자", "목적지존", "목적지",
    "서비스", "애플리케이션", "설명", "log_end", "log_setting",
]
MAX_SHEET_ROWS = 1_048_000


def _description(c: Candidate, log_period: str) -> str:
    log = f" / 로그 {log_period}" if log_period else ""
    split = f" / 분할 {c.part}/{c.parts}" if c.parts > 1 else ""
    return f"분석정책 / 기준정책: {c.base_policy} / 서비스: {c.group}{log}{split} / 통신 {c.flow_count}건"


def _stage(prefix: int) -> str:
    return "단일 IP" if prefix == 32 else f"최대 /{prefix}"


def paste_rows(candidates: list[Candidate], scope: PolicyScope, log_period: str) -> list[list[str]]:
    """정책마다 첫 행에 정책 정보를 쓰고, 출발지·목적지·서비스·애플리케이션은 한 행에 하나씩 쓴다.

    한 칸에 값이 몰려 엑셀에서 잘리거나 빠지는 일을 막는다. 둘째 행부터는 정책명이 비어 있어
    편집모드 붙여넣기가 앞 정책에 이어 붙인다.
    """
    rows: list[list[str]] = []
    for c in candidates:
        src, dst, svc, app = c.sources, c.destinations, c.services, c.applications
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


def _write_sheet(wb: Workbook, title: str, header: list[str], data: list[list]) -> None:
    ws = wb.create_sheet(title)
    _set_widths(ws, [header, *data])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(header))}1"
    ws.append(_header(ws, header))
    for row in data[:MAX_SHEET_ROWS]:
        ws.append([_cell(ws, v) for v in row])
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
    """보고용 한 장: 기존 광대역 정책 대비 비율, 로그·검증 숫자, 분석정책 목록."""
    base, after, cov = report["base"], report["after"], report["coverage"]
    ws = wb.create_sheet("결과 요약")
    header = ["분석정책명", "서비스구분", "출발지 수", "목적지 수", "서비스", "기존 대비", "축약", "분할"]
    policy_rows = [
        [c.name, c.group, len(c.sources), len(c.destinations), ", ".join(c.services),
         pct_text(r), _stage(c.prefix), f"{c.part}/{c.parts}"]
        for c, r in zip(candidates, report["policy_coverage"])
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
    flows: list[Flow],
    assignments: list[str],
    out_of_scope: list[tuple[Flow, str]],
    other_protocol: list[Flow],
    verify: VerifyResult,
    report: dict | None = None,
) -> bytes:
    by_name = {c.name: c for c in candidates}
    wb = Workbook(write_only=True)
    if report is not None:
        _write_report(wb, report, candidates)

    policy = []
    for r in rows:
        c = by_name.get(r[0]) if r[0] else None
        policy.append([*r, c.base_policy if c else "", c.group if c else ""])
    _write_sheet(wb, "분석정책", PASTE_HEADER + ["기준정책", "서비스구분"], policy)

    _write_sheet(
        wb, "묶음 요약",
        ["분석정책명", "기준정책", "서비스구분", "출발지존", "목적지존", "통신 수",
         "출발지 전", "출발지 후", "목적지 전", "목적지 후", "축약 단계", "분할", "객체 한도 초과", "서비스 넓힘"],
        [[c.name, c.base_policy, c.group, c.from_zone, c.to_zone, c.flow_count,
          c.src_before, len(c.sources), c.dst_before, len(c.destinations),
          _stage(c.prefix), f"{c.part}/{c.parts}", "예" if c.over_limit else "아니오",
          "예" if c.services_widened else "아니오"] for c in candidates],
    )

    _write_sheet(
        wb, "통신-정책 대응",
        ["출발지", "목적지", "프로토콜", "포트", "애플리케이션", "분석정책명"],
        [[*_flow_cells(f), name] for f, name in zip(flows, assignments)],
    )

    manual = [[*_flow_cells(f), reason] for f, reason in out_of_scope]
    manual += [[*_flow_cells(f), "tcp/udp 외 프로토콜"] for f in other_protocol]
    manual += [[*_flow_cells(f), "분석정책에 포함되지 않음(검증 실패)"] for f in verify.missing]
    if verify.over:
        manual += [[], ["과허용 검증 실패"], ["분석정책명", "사유"]]
        manual += [[name, reason] for name, reason in verify.over]
    _write_sheet(wb, "범위 밖·수동 확인", ["출발지", "목적지", "프로토콜", "포트", "애플리케이션", "사유"], manual)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
