"""Splunk 로그 CSV 읽기, 컬럼 추정, 중복 제거."""

import csv
import io
import logging
from typing import Optional

from app.services.wide_policy.ipnum import ip_to_int
from app.services.wide_policy.types import ColumnMapping, DedupResult, Flow

logger = logging.getLogger(__name__)

MAX_BAD_EXAMPLES = 200

_CANDIDATES = {
    "src_ip": ["src_ip", "src", "source", "src_addr"],
    "dst_ip": ["dest_ip", "dst_ip", "dst", "dest", "destination"],
    "protocol": ["transport", "protocol", "proto"],
    "dst_port": ["dest_port", "dst_port", "dport"],
    "src_zone": ["src_zone", "from_zone", "from"],
    "dst_zone": ["dest_zone", "dst_zone", "to_zone", "to"],
    "application": ["app", "application"],
    "time": ["_time", "time", "receive_time"],
}

_TCP = {"tcp", "6"}
_UDP = {"udp", "17"}
_ICMP = {"icmp", "1"}


def decode_csv(raw: bytes) -> str:
    """BOM이면 utf-16, 아니면 utf-8-sig -> cp949, 모두 실패하면 utf-8(replace)."""
    encodings = ["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ["utf-8-sig", "cp949"]
    for enc in encodings:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    logger.warning("로그 CSV의 인코딩을 판별하지 못해 읽을 수 없는 글자는 대체 문자로 바꿔 읽었습니다.")
    return raw.decode("utf-8", errors="replace")


def preview(raw: bytes, n: int = 5) -> tuple[list[str], list[list[str]]]:
    reader = csv.reader(io.StringIO(decode_csv(raw)))
    header = next(reader, [])
    rows = []
    for row in reader:
        if len(rows) >= n:
            break
        rows.append(row)
    return header, rows


def guess_mapping(header: list[str]) -> dict[str, Optional[str]]:
    lower = {h.strip().lower(): h for h in header}
    result: dict[str, Optional[str]] = {}
    for key, names in _CANDIDATES.items():
        result[key] = next((lower[n] for n in names if n in lower), None)
    return result


def _normalize_protocol(value: str) -> Optional[str]:
    v = value.strip().lower()
    if v in _TCP:
        return "tcp"
    if v in _UDP:
        return "udp"
    if v in _ICMP:
        return "icmp"
    return v or None


def dedup_flows(raw: bytes, mapping: ColumnMapping, use_zones: bool) -> DedupResult:
    reader = csv.reader(io.StringIO(decode_csv(raw)))
    header = next(reader, [])
    index = {h: i for i, h in enumerate(header)}

    def col(name: Optional[str]) -> Optional[int]:
        return index.get(name) if name else None

    i_src, i_dst = col(mapping.src_ip), col(mapping.dst_ip)
    i_proto, i_port = col(mapping.protocol), col(mapping.dst_port)
    i_szone = col(mapping.src_zone) if use_zones else None
    i_dzone = col(mapping.dst_zone) if use_zones else None
    i_app, i_time = col(mapping.application), col(mapping.time)
    for label, i in (("src_ip", i_src), ("dst_ip", i_dst), ("protocol", i_proto), ("dst_port", i_port)):
        if i is None:
            raise ValueError(f"CSV에 매핑된 컬럼이 없습니다: {label}")

    def cell(row: list[str], i: Optional[int]) -> str:
        return row[i].strip() if i is not None and i < len(row) else ""

    flows: set[Flow] = set()
    others: set[Flow] = set()
    total = bad = 0
    examples: list[tuple[int, str]] = []
    tmin = tmax = None

    for row in reader:
        if not row:
            continue
        total += 1
        try:
            src = ip_to_int(cell(row, i_src))
            dst = ip_to_int(cell(row, i_dst))
            proto = _normalize_protocol(cell(row, i_proto))
            if proto is None:
                raise ValueError("프로토콜 없음")
            if proto in ("tcp", "udp"):
                try:
                    port = int(cell(row, i_port))
                except ValueError:
                    raise ValueError(f"포트 오류: {cell(row, i_port)!r}")
                if not 0 <= port <= 65535:
                    raise ValueError(f"포트 범위 오류: {port}")
            else:
                port = 0
        except ValueError as e:
            bad += 1
            if len(examples) < MAX_BAD_EXAMPLES:
                examples.append((reader.line_num, str(e)))
            continue

        flow = Flow(cell(row, i_szone), cell(row, i_dzone), src, dst, proto, port, cell(row, i_app))
        (flows if proto in ("tcp", "udp") else others).add(flow)

        t = cell(row, i_time)
        if t:
            tmin = t if tmin is None or t < tmin else tmin
            tmax = t if tmax is None or t > tmax else tmax

    return DedupResult(sorted(flows), sorted(others), total, bad, examples, tmin, tmax)
