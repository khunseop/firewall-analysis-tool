"""와이드 정책 분석: 플로우를 서비스 묶음으로 분류한다."""

import json
import logging
import re
from typing import Callable

from app.crud import crud_settings
from app.services.wide_policy.types import Flow

logger = logging.getLogger(__name__)

SETTING_KEY = "wide_policy_service_groups"
OTHER_WELL_KNOWN = "기타 잘 알려진 포트"
RANDOM_PORTS = "랜덤 포트"
OTHER_APPS = "기타 애플리케이션"
RESERVED_NAMES = frozenset({OTHER_WELL_KNOWN, RANDOM_PORTS, OTHER_APPS})

_WELL_KNOWN_MAX = 1024
_LITERAL_RE = re.compile(r"^(tcp|udp)/(\d+)(?:-(\d+))?$")


def _svc(*specs: str) -> list[str]:
    """'tcp:80,443' 형태 약식을 'tcp/80','tcp/443' 리터럴 목록으로 푼다."""
    out = []
    for spec in specs:
        proto, ports = spec.split(":")
        out.extend(f"{proto}/{p}" for p in ports.split(","))
    return out


def _g(name: str, services: list[str], applications: list[str]) -> dict:
    return {"name": name, "services": services, "applications": applications}


DEFAULT_SERVICE_GROUPS: list[dict] = [
    _g("웹", _svc("tcp:80,443,8000,8080,8443,8888,3000"), ["web-browsing", "ssl"]),
    _g("프록시", _svc("tcp:3128,8081"), ["http-proxy"]),
    _g("WAS", _svc("tcp:7001,7002,8009,9043,9060,9443,4848"), []),
    _g("DB", _svc("tcp:1433,1434,1521,1522,3306,5432,50000,27017,6379,9042"),
       ["mssql-db", "oracle", "mysql", "postgres", "mongodb", "redis"]),
    _g("원격접속", _svc("tcp:22,23,3389,5900,5938"), ["ssh", "telnet", "ms-rdp", "vnc", "teamviewer"]),
    _g("파일공유", _svc("tcp:139,445,2049,111", "udp:137,138,2049,111"),
       ["ms-ds-smb", "netbios-ss", "netbios-ns", "nfs"]),
    _g("파일전송", _svc("tcp:20,21,989,990", "udp:69"), ["ftp", "tftp"]),
    _g("DNS", _svc("tcp:53", "udp:53"), ["dns"]),
    _g("메일", _svc("tcp:25,110,143,465,587,993,995"), ["smtp", "pop3", "imap"]),
    _g("시간동기화", _svc("udp:123"), ["ntp"]),
    _g("모니터링", _svc("tcp:161,10050,10051", "udp:161,162"), ["snmp", "zabbix"]),
    _g("로그수집", _svc("tcp:514,6514,9997,8088", "udp:514"), ["syslog", "splunk"]),
    _g("인증·디렉터리", _svc("tcp:49,88,389,464,636,3268,3269", "udp:88,464,1812,1813"),
       ["ldap", "kerberos", "radius", "tacacs-plus"]),
    _g("윈도우관리", _svc("tcp:135,5985,5986"), ["msrpc", "winrm"]),
    _g("DHCP", _svc("udp:67,68"), ["dhcp"]),
    _g("메시지큐", _svc("tcp:1883,5671,5672,8883,9092,61616"), ["amqp", "kafka", "mqtt"]),
    _g("검색·캐시", _svc("tcp:9200,9300,11211"), ["elasticsearch", "memcached"]),
    _g("VPN", _svc("tcp:1194,1723", "udp:500,1194,4500"), ["ike", "ipsec-esp-udp", "openvpn", "pptp"]),
    _g("프린터", _svc("tcp:515,631,9100"), ["lpd", "ipp", "jetdirect"]),
    _g("음성·영상", _svc("tcp:554,1935,5060,5061", "udp:5060"), ["sip", "rtsp", "rtmp"]),
    _g("백업·스토리지", _svc("tcp:1556,3260,10000,13724"), ["ndmp", "netbackup", "iscsi"]),
]


def _parse_literal(group_name: str, literal) -> tuple[str, int, int]:
    m = _LITERAL_RE.match(literal) if isinstance(literal, str) else None
    if not m:
        raise ValueError(
            f"묶음 '{group_name}'의 서비스 '{literal}'이(가) 올바르지 않습니다. "
            "'tcp/80', 'udp/53', 'tcp/8000-8010' 형식이어야 합니다."
        )
    proto, lo = m.group(1), int(m.group(2))
    hi = int(m.group(3)) if m.group(3) else lo
    if not (1 <= lo <= hi <= 65535):
        raise ValueError(
            f"묶음 '{group_name}'의 서비스 '{literal}' 포트 범위가 올바르지 않습니다 (1~65535, 시작 <= 끝)."
        )
    return proto, lo, hi


def validate_groups(groups: list[dict]) -> list[dict]:
    """묶음 설정을 검증하고 정규화한 사본을 반환한다. 잘못되면 ValueError."""
    if not isinstance(groups, list):
        raise ValueError("서비스 묶음 설정은 목록이어야 합니다.")
    result = []
    names: set[str] = set()
    owners: dict[str, list[tuple[int, int, str]]] = {"tcp": [], "udp": []}
    for g in groups:
        if not isinstance(g, dict):
            raise ValueError("서비스 묶음 항목은 객체여야 합니다.")
        raw_name = g.get("name")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name:
            raise ValueError("서비스 묶음 이름이 비어 있습니다.")
        if name in RESERVED_NAMES:
            raise ValueError(f"'{name}'은(는) 예약된 이름이라 묶음 이름으로 쓸 수 없습니다.")
        if name in names:
            raise ValueError(f"서비스 묶음 이름 '{name}'이(가) 중복되었습니다.")
        names.add(name)
        services = g.get("services") or []
        applications = g.get("applications") or []
        if not isinstance(services, list) or not isinstance(applications, list):
            raise ValueError(f"묶음 '{name}'의 services/applications는 목록이어야 합니다.")
        for lit in services:
            proto, lo, hi = _parse_literal(name, lit)
            for olo, ohi, owner in owners[proto]:
                if lo <= ohi and olo <= hi:
                    raise ValueError(
                        f"서비스 '{lit}'이(가) 묶음 '{owner}'와(과) '{name}'에 중복되었습니다."
                    )
            owners[proto].append((lo, hi, name))
        result.append({
            "name": name,
            "services": [str(s) for s in services],
            "applications": [str(a) for a in applications],
        })
    return result


async def load_groups(db) -> list[dict]:
    """설정에 저장된 묶음을 읽는다. 없거나 깨졌으면 기본값."""
    row = await crud_settings.get_setting(db, SETTING_KEY)
    if row is None or not row.value:
        return DEFAULT_SERVICE_GROUPS
    try:
        return validate_groups(json.loads(row.value))
    except (ValueError, TypeError) as e:
        logger.warning("와이드 정책 서비스 묶음 설정이 올바르지 않아 기본값을 사용합니다: %s", e)
        return DEFAULT_SERVICE_GROUPS


def group_of(flow: Flow, groups: list[dict], by_application: bool) -> str:
    """플로우가 속한 묶음 이름. 애플리케이션이 비어 있으면 포트 기준으로 되돌아간다."""
    if by_application and flow.application:
        app = flow.application.lower()
        for g in groups:
            if any(a.lower() == app for a in g["applications"]):
                return g["name"]
        return OTHER_APPS
    for g in groups:
        for lit in g["services"]:
            proto, lo, hi = _parse_literal(g["name"], lit)
            if proto == flow.protocol and lo <= flow.dst_port <= hi:
                return g["name"]
    return OTHER_WELL_KNOWN if flow.dst_port <= _WELL_KNOWN_MAX else RANDOM_PORTS


def make_classifier(groups: list[dict], by_application: bool) -> Callable[[Flow], str]:
    """group_of와 같은 결과를 내는 분류 함수. 묶음 표를 미리 사전으로 펼쳐 둔다."""
    apps: dict[str, str] = {}
    ports: dict[tuple[str, int], str] = {}
    for g in groups:
        for a in g["applications"]:
            apps.setdefault(a.lower(), g["name"])
        for lit in g["services"]:
            proto, lo, hi = _parse_literal(g["name"], lit)
            for p in range(lo, hi + 1):
                ports.setdefault((proto, p), g["name"])

    def classify(flow: Flow) -> str:
        if by_application and flow.application:
            return apps.get(flow.application.lower(), OTHER_APPS)
        name = ports.get((flow.protocol, flow.dst_port))
        if name is not None:
            return name
        return OTHER_WELL_KNOWN if flow.dst_port <= _WELL_KNOWN_MAX else RANDOM_PORTS

    return classify
