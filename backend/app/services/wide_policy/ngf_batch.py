"""SECUI NGF 배치파일(엑셀) 생성: 그룹객체 배치파일과 정책 배치파일.

입력은 결과 JSON의 후보 dict(name, from_zone, to_zone, sources, destinations, services, description).
장비 양식과 다르면 아래 헤더·고정값 상수만 고친다.
"""
import io
from dataclasses import dataclass
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment

from app.core.excel_safe import excel_safe

ZONE_CODES = {"INT": 1, "EXT": 2, "DMZ": 3, "ANY": 5}
ZONE_INITIAL = {1: "I", 2: "E", 3: "D", 5: "A"}
GROUP_THRESHOLD = 60  # 정책 한 칸 최대 객체 수. 넘으면 그룹객체로 묶는다
MAX_SERVICES = 60
GROUP_NAME_MAX = 48
GROUP_DESC_MAX = 128

GROUP_HEADER = ["Zone", "그룹 이름", "설명", "객체 타입", "객체 이름", "도메인 이름", "IP", "객체 설명", "사용 여부", "구분"]

# (1행 상위 이름, 2행 세부 이름). 세부가 None이면 1~2행 세로 병합 단독 칸
POLICY_COLUMNS: list[tuple[str, Optional[str]]] = [
    ("Rule Number", None), ("Rule Group", None), ("Rule Name", None), ("Enable", None), ("Action", None),
    ("From", "Zone"), ("From", "Group OBJ Name"), ("From", "Type(H/N/D)"),
    ("From", "Host, Network, Domain OBJ Name"), ("From", "IP, Domain"), ("From", "User Type"),
    ("From", "User, User Group"),
    ("To", "Zone"), ("To", "Group OBJ Name"), ("To", "Type(H/N/D)"),
    ("To", "Host, Network, Domain OBJ Name"), ("To", "IP, Domain"),
    ("Service", "Group OBJ Name"), ("Service", "Service OBJ Name"), ("Service", "Protocol"),
    ("Service", "Service Port"),
    ("Time", None), ("Comment", None), ("Bidirection", None), ("Log", None), ("TCP Flag", None),
]
POLICY_FIXED = {"Rule Group": "default", "Enable": 1, "Action": "ALLOW", "Bidirection": 0, "Log": 1, "TCP Flag": 0}


@dataclass
class NgfRule:
    number: int
    name: str
    description: str
    src_zone: Optional[int]
    dst_zone: Optional[int]
    src_group: Optional[str]
    dst_group: Optional[str]
    sources: list[str]
    destinations: list[str]
    services: list[str]


def zone_code(name: str) -> Optional[int]:
    v = (name or "").strip()
    if v.upper() in ZONE_CODES:
        return ZONE_CODES[v.upper()]
    return int(v) if v.isdigit() else None


def object_type(literal: str) -> str:
    return "N" if ("/" in literal or "-" in literal) else "H"


def member_name(literal: str, zone: Optional[int]) -> str:
    """장비 자동 생성 규칙을 흉내 낸 객체 이름: <IP(/는 _)>_<존 머리글자><H|N>."""
    return f"{literal.replace('/', '_')}_{ZONE_INITIAL.get(zone, '')}{object_type(literal)}"


def _group_name(base: str, suffix: str, used: set[str]) -> str:
    n = 1
    while True:
        tag = "" if n == 1 else f"_{n}"
        name = base[:GROUP_NAME_MAX - len(suffix) - len(tag)] + tag + suffix
        if name not in used:
            used.add(name)
            return name
        n += 1


def plan(cands: list[dict]) -> list[NgfRule]:
    used: set[str] = set()
    rules = []
    for i, c in enumerate(cands, 1):
        src, dst = list(c.get("sources") or []), list(c.get("destinations") or [])
        rules.append(NgfRule(
            number=i,
            name=c["name"],
            description=c.get("description") or "",
            src_zone=zone_code(c.get("from_zone", "")),
            dst_zone=zone_code(c.get("to_zone", "")),
            src_group=_group_name(c["name"], "_SRC", used) if len(src) > GROUP_THRESHOLD else None,
            dst_group=_group_name(c["name"], "_DST", used) if len(dst) > GROUP_THRESHOLD else None,
            sources=src,
            destinations=dst,
            services=list(c.get("services") or []),
        ))
    return rules


def ngf_summary(cands: list[dict]) -> dict:
    rules = plan(cands)
    return {
        "group_count": sum((r.src_group is not None) + (r.dst_group is not None) for r in rules),
        "zone_missing": any(r.src_zone is None or r.dst_zone is None for r in rules),
        "service_over": [r.name for r in rules if len(r.services) > MAX_SERVICES],
    }


def _require_zones(rules: list[NgfRule]) -> None:
    bad = [r.name for r in rules if r.src_zone is None or r.dst_zone is None]
    if bad:
        raise ValueError(f"존이 비어 있는 정책: {', '.join(bad[:5])}")


def _service(literal: str) -> tuple[str, str]:
    proto, _, port = literal.partition("/")
    return proto.upper(), port


def _append(ws, values: list) -> None:
    """한 행을 쓴다. 문자열은 수식으로 해석되지 않게 항상 문자열 셀로."""
    r = ws.max_row + 1 if ws.max_row > 1 or ws.cell(1, 1).value is not None else 1
    for c, v in enumerate(values, 1):
        if v is None:
            continue
        cell = ws.cell(r, c, excel_safe(v) if isinstance(v, str) else v)
        if isinstance(v, str):
            cell.data_type = "s"


def _save(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_group_xlsx(cands: list[dict]) -> bytes:
    rules = plan(cands)
    _require_zones(rules)
    wb = Workbook()
    ws = wb.active
    _append(ws, GROUP_HEADER)
    count = 0
    for r in rules:
        for group, zone, members, label in (
            (r.src_group, r.src_zone, r.sources, "출발지"),
            (r.dst_group, r.dst_zone, r.destinations, "목적지"),
        ):
            if group is None:
                continue
            desc = f"{r.name} {label}"[:GROUP_DESC_MAX]
            for m in members:
                t = object_type(m)
                _append(ws, [zone, group, desc, t, member_name(m, zone), None, m, None, None, None])
                count += 1
    if count == 0:
        raise ValueError("그룹객체가 필요한 정책이 없습니다.")
    return _save(wb)


def _write_policy_header(ws) -> None:
    center = Alignment(horizontal="center", vertical="center")
    col = 1
    while col <= len(POLICY_COLUMNS):
        top, sub = POLICY_COLUMNS[col - 1]
        if sub is None:
            ws.cell(1, col, top).alignment = center
            ws.merge_cells(start_row=1, start_column=col, end_row=2, end_column=col)
            col += 1
            continue
        end = col
        while end < len(POLICY_COLUMNS) and POLICY_COLUMNS[end][0] == top and POLICY_COLUMNS[end][1] is not None:
            end += 1
        ws.cell(1, col, top).alignment = center
        if end > col:
            ws.merge_cells(start_row=1, start_column=col, end_row=1, end_column=end)
        for c in range(col, end + 1):
            ws.cell(2, c, POLICY_COLUMNS[c - 1][1]).alignment = center
        col = end + 1


def build_policy_xlsx(cands: list[dict], inline_groups: bool = False, comment: str = "") -> bytes:
    """inline_groups=True면 그룹 배치파일 없이 쓰는 버전: 그룹 쪽은 행마다 같은 그룹 이름과
    멤버 객체(타입·이름·IP)를 적어 정책 등록 때 그룹까지 만들게 한다.
    comment는 사용자가 입력한 값을 모든 정책 첫 행에 그대로 쓴다(자동 설명은 넣지 않음)."""
    rules = plan(cands)
    _require_zones(rules)
    idx = {key: i for i, key in enumerate(POLICY_COLUMNS)}
    wb = Workbook()
    ws = wb.active
    _write_policy_header(ws)
    for r in rules:
        src = [] if r.src_group and not inline_groups else r.sources
        dst = [] if r.dst_group and not inline_groups else r.destinations
        for i in range(max(len(src), len(dst), len(r.services), 1)):
            row: list = [None] * len(POLICY_COLUMNS)

            def put(top, sub, value):
                row[idx[(top, sub)]] = value

            put("Rule Number", None, r.number)
            if i == 0:
                put("Rule Name", None, r.name)
                put("Comment", None, comment or None)
                for k, v in POLICY_FIXED.items():
                    put(k, None, v)
            for side, zone, group, items in (("From", r.src_zone, r.src_group, src), ("To", r.dst_zone, r.dst_group, dst)):
                if group and inline_groups:
                    if i < len(items):
                        put(side, "Zone", zone)
                        put(side, "Group OBJ Name", group)
                        put(side, "Type(H/N/D)", object_type(items[i]))
                        put(side, "Host, Network, Domain OBJ Name", member_name(items[i], zone))
                        put(side, "IP, Domain", items[i])
                elif i == 0 and group:
                    put(side, "Zone", zone)
                    put(side, "Group OBJ Name", group)
                elif i < len(items):
                    put(side, "Zone", zone)
                    put(side, "Type(H/N/D)", object_type(items[i]))
                    put(side, "IP, Domain", items[i])
            if i < len(r.services):
                proto, port = _service(r.services[i])
                put("Service", "Service OBJ Name", f"{proto}_{port}")
                put("Service", "Protocol", proto)
                put("Service", "Service Port", port)
            _append(ws, row)
    return _save(wb)
