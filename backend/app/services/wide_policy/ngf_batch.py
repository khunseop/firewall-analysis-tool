"""SECUI NGF 배치파일(엑셀) 생성: 그룹객체 배치파일과 정책 배치파일.

입력은 후보 dict(name, from_zone, to_zone, sources, destinations, services[, action, disabled]).
출발지·목적지 값은 IP 리터럴 또는 장비 객체·그룹 이름, 서비스는 `tcp/443`·`icmp` 리터럴 또는 서비스·서비스그룹 이름.
ObjectIndex(장비 객체 색인)를 주면 같은 값·같은 존 기존 객체를 재활용하고, 없는 이름은 오류로 본다.
장비 양식과 다르면 아래 헤더·고정값 상수만 고친다.
"""
import io
import re
from dataclasses import dataclass, field
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment

from app.core.excel_safe import excel_safe
from app.services.normalize import parse_ipv4_numeric
from app.services.wide_policy.ngf_objects import ObjectIndex

ZONE_CODES = {"INT": 1, "EXT": 2, "DMZ": 3, "ANY": 5}
ZONE_INITIAL = {1: "I", 2: "E", 3: "D", 5: "A"}
ZONE_NAME_BY_CODE = {v: k for k, v in ZONE_CODES.items()}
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
POLICY_FIXED = {"Rule Group": "default", "Bidirection": 0, "Log": 1, "TCP Flag": 0}


_IP_LITERAL = re.compile(r"^\d{1,3}(\.\d{1,3}){3}(/\d{1,2}|-\d{1,3}(\.\d{1,3}){3})?$")
_SVC_LITERAL = re.compile(r"^(tcp|udp)/\d+(-\d+)?$", re.IGNORECASE)


@dataclass
class Entry:
    """정책 출발지·목적지 한 행. group만 있으면 기존 그룹 참조, new_group이면 새로 만들 그룹의 멤버."""
    group: Optional[str] = None
    new_group: bool = False
    type: Optional[str] = None
    name: Optional[str] = None
    ip: Optional[str] = None


@dataclass
class SvcEntry:
    group: Optional[str] = None
    name: Optional[str] = None
    protocol: Optional[str] = None
    port: Optional[str] = None


@dataclass
class NgfRule:
    number: int
    name: str
    action: str
    enabled: bool
    src_zone: Optional[int]
    dst_zone: Optional[int]
    src: list[Entry]
    dst: list[Entry]
    services: list[SvcEntry]
    src_group: Optional[str] = None  # 새로 만들 그룹 이름
    dst_group: Optional[str] = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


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


def _is_ip(token: str) -> bool:
    return bool(_IP_LITERAL.match(token))


def _addr_entries(tokens: list[str], zone: Optional[int], idx: Optional[ObjectIndex], rule: NgfRule, label: str):
    """(그룹에 넣을 수 있는 항목, 기존 그룹 참조 항목)"""
    zone_name = ZONE_NAME_BY_CODE.get(zone)
    plain: list[Entry] = []
    groups: list[Entry] = []
    for t in tokens:
        t = t.strip()
        if not t or t.lower() == "any":
            continue
        if _is_ip(t):
            _, start, end = parse_ipv4_numeric(t)
            reused = idx.addr.get((start, end, zone_name)) if idx and zone_name and start is not None else None
            if reused is None and idx is not None:
                auto = member_name(t, zone)
                other = idx.addr_names.get(auto)
                if other and (other[3], other[4]) != (start, end):
                    rule.warnings.append(f"{rule.name}: 새 객체 이름 {auto}이(가) 장비에 다른 값({other[0]})으로 이미 있음")
            plain.append(Entry(type=object_type(t), name=reused, ip=t))
        elif idx is not None and t in idx.addr_names:
            value, typ, _, _, _ = idx.addr_names[t]
            plain.append(Entry(type=typ, name=t, ip=value))
        elif idx is not None and t in idx.groups:
            groups.append(Entry(group=t))
        else:
            rule.errors.append(f"{rule.name}: {label} '{t}'은(는) IP가 아니고 장비 객체에도 없음")
    return plain, groups


def _svc_entries(tokens: list[str], idx: Optional[ObjectIndex], rule: NgfRule) -> list[SvcEntry]:
    out = []
    for t in tokens:
        t = t.strip()
        if not t or t.lower() == "any":
            continue
        if t.lower() == "icmp":
            # 장비에 ICMP 서비스 객체가 있으면 이름순 첫 번째를 재활용, 없으면 ICMP 프로토콜 행
            reused = min((n for n, (p, _) in idx.service_names.items() if p == "ICMP"), default=None) if idx else None
            out.append(SvcEntry(name=reused or "ICMP", protocol="ICMP", port=""))
        elif _SVC_LITERAL.match(t):
            proto, port = _service(t)
            lo, _, hi = port.partition("-")
            reused = idx.services.get((proto.lower(), int(lo), int(hi or lo))) if idx else None
            out.append(SvcEntry(name=reused or f"{proto}_{port}", protocol=proto, port=port))
        elif idx is not None and t in idx.service_names:
            proto, port = idx.service_names[t]
            out.append(SvcEntry(name=t, protocol=proto or None, port=port or None))
        elif idx is not None and t in idx.service_groups:
            out.append(SvcEntry(group=t))
        else:
            rule.errors.append(f"{rule.name}: 서비스 '{t}'은(는) tcp/udp 값이 아니고 장비 서비스에도 없음")
    return out


def _tokens(v) -> list[str]:
    if isinstance(v, str):
        return [x for x in v.split(",")]
    return list(v or [])


def plan(cands: list[dict], index: Optional[ObjectIndex] = None) -> list[NgfRule]:
    used: set[str] = set(index.groups) if index else set()
    rules = []
    for i, c in enumerate(cands, 1):
        rule = NgfRule(
            number=i,
            name=c["name"],
            action="DENY" if str(c.get("action", "allow")).lower() == "deny" else "ALLOW",
            enabled=not bool(c.get("disabled")),
            src_zone=zone_code(c.get("from_zone", "")),
            dst_zone=zone_code(c.get("to_zone", "")),
            src=[], dst=[], services=[],
        )
        for side, label, zone, tokens, suffix in (
            ("src", "출발지", rule.src_zone, _tokens(c.get("sources")), "_SRC"),
            ("dst", "목적지", rule.dst_zone, _tokens(c.get("destinations")), "_DST"),
        ):
            plain, groups = _addr_entries(tokens, zone, index, rule, label)
            if len(plain) + len(groups) > GROUP_THRESHOLD and plain:
                g = _group_name(rule.name, suffix, used)
                setattr(rule, f"{side}_group", g)
                plain = [Entry(group=g, new_group=True, type=e.type, name=e.name or member_name(e.ip, zone), ip=e.ip)
                         for e in plain]
            setattr(rule, side, groups + plain)
        rule.services = _svc_entries(_tokens(c.get("services")), index, rule)
        rules.append(rule)
    return rules


def ngf_summary(cands: list[dict], index: Optional[ObjectIndex] = None) -> dict:
    rules = plan(cands, index)
    return {
        "group_count": sum((r.src_group is not None) + (r.dst_group is not None) for r in rules),
        "zone_missing": any(r.src_zone is None or r.dst_zone is None for r in rules),
        "service_over": [r.name for r in rules if len(r.services) > MAX_SERVICES],
        "errors": [e for r in rules for e in r.errors],
        "warnings": [w for r in rules for w in r.warnings],
    }


def _check(rules: list[NgfRule]) -> None:
    bad = [r.name for r in rules if r.src_zone is None or r.dst_zone is None]
    if bad:
        raise ValueError(f"존이 비어 있는 정책: {', '.join(bad[:5])}")
    errors = [e for r in rules for e in r.errors]
    if errors:
        raise ValueError("; ".join(errors[:5]))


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


def build_group_xlsx(cands: list[dict], index: Optional[ObjectIndex] = None) -> bytes:
    rules = plan(cands, index)
    _check(rules)
    wb = Workbook()
    ws = wb.active
    _append(ws, GROUP_HEADER)
    count = 0
    for r in rules:
        for zone, entries, label in ((r.src_zone, r.src, "출발지"), (r.dst_zone, r.dst, "목적지")):
            for e in entries:
                if not e.new_group:
                    continue
                desc = f"{r.name} {label}"[:GROUP_DESC_MAX]
                _append(ws, [zone, e.group, desc, e.type, e.name, None, e.ip, None, None, None])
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


def _side_rows(entries: list[Entry], inline_groups: bool) -> list[Entry]:
    if inline_groups:
        return entries
    out, seen = [], set()
    for e in entries:
        if e.new_group:
            if e.group not in seen:
                seen.add(e.group)
                out.append(Entry(group=e.group))
        else:
            out.append(e)
    return out


def build_policy_xlsx(
    cands: list[dict], inline_groups: bool = False, comment: str = "", index: Optional[ObjectIndex] = None,
) -> bytes:
    """inline_groups=True면 그룹 배치파일 없이 쓰는 버전: 새 그룹 쪽은 행마다 같은 그룹 이름과
    멤버 객체(타입·이름·IP)를 적어 정책 등록 때 그룹까지 만들게 한다.
    comment는 사용자가 입력한 값을 모든 정책 첫 행에 그대로 쓴다(자동 설명은 넣지 않음)."""
    rules = plan(cands, index)
    _check(rules)
    idx = {key: i for i, key in enumerate(POLICY_COLUMNS)}
    wb = Workbook()
    ws = wb.active
    _write_policy_header(ws)
    for r in rules:
        src, dst = _side_rows(r.src, inline_groups), _side_rows(r.dst, inline_groups)
        for i in range(max(len(src), len(dst), len(r.services), 1)):
            row: list = [None] * len(POLICY_COLUMNS)

            def put(top, sub, value):
                row[idx[(top, sub)]] = value

            put("Rule Number", None, r.number)
            if i == 0:
                put("Rule Name", None, r.name)
                put("Enable", None, 1 if r.enabled else 0)
                put("Action", None, r.action)
                put("Comment", None, comment or None)
                for k, v in POLICY_FIXED.items():
                    put(k, None, v)
            for side, zone, items in (("From", r.src_zone, src), ("To", r.dst_zone, dst)):
                if i < len(items):
                    e = items[i]
                    put(side, "Zone", zone)
                    put(side, "Group OBJ Name", e.group)
                    put(side, "Type(H/N/D)", e.type)
                    put(side, "Host, Network, Domain OBJ Name", e.name)
                    put(side, "IP, Domain", e.ip)
            if i < len(r.services):
                e = r.services[i]
                put("Service", "Group OBJ Name", e.group)
                put("Service", "Service OBJ Name", e.name)
                put("Service", "Protocol", e.protocol)
                put("Service", "Service Port", e.port)
            _append(ws, row)
    return _save(wb)
