"""
PAN-OS `set`/`move` CLI 명령어 텍스트 생성 순수 로직.

사내 SecToolkit 프로젝트의 PaloAltoService.generate_command를 이식했습니다
(문서: /Users/hoon/Code/SecToolkit/docs/paloalto-cli-generator.md).
장비에 직접 반영하지 않고, 사용자가 검토 후 실행할 CLI 텍스트만 만듭니다.
"""

import re
from typing import Dict, Optional, Tuple

from app.schemas.policy_builder import MoveTarget, NewObjectSpec, NewPolicyRow

_MULTI_VALUE_FIELDS = [
    ("from", "from_zone"),
    ("source", "source"),
    ("source-user", "source_user"),
    ("to", "to_zone"),
    ("destination", "destination"),
    ("service", "service"),
    ("application", "application"),
]


_ZERO_WIDTH = re.compile(r"[\u200b-\u200d\u2060\ufeff]")
_ANY_SPACE = re.compile(r"\s")


def _clean(value: str) -> str:
    """
    엑셀·웹·메신저에서 붙여넣은 값에 섞인 NBSP·전각 공백·탭은 일반 공백으로, 제로폭 문자는 제거한다.
    PAN-OS 이름에는 일반 공백만 허용되므로(영문·숫자·공백·하이픈·밑줄) 같은 이름을 가리키게 되고,
    복사한 명령어를 메모장에서 찾기/바꾸기할 때도 공백이 한 종류로 통일된다.
    """
    return _ANY_SPACE.sub(" ", _ZERO_WIDTH.sub("", value)).strip()


def _quote_if_needed(value: str) -> str:
    value = _clean(value)
    return f'"{value}"' if " " in value else value


def _split_multi_value(raw: str) -> list:
    items = (_clean(item) for item in re.split(r"[,\n]", raw or ""))
    return [item for item in items if item]


# PAN-OS는 한 명령에 값이 대략 500개를 넘으면 받지 않는다. 다중값 필드 값의 합이 이 이상이면
# 같은 정책에 대한 set 명령을 여러 줄로 나눈다(리스트 필드 set은 기존 값에 append됨).
SPLIT_THRESHOLD = 300
VALUES_PER_LINE = 150


def _format_items(items: list) -> str:
    """1개면 값 그대로, 2개 이상이면 PAN-OS 리스트 문법 `[ a b c ]`."""
    quoted = [_quote_if_needed(item) for item in items]
    return quoted[0] if len(quoted) == 1 else "[ " + " ".join(quoted) + " ]"


def _first_line_shares(fields: list, limit: int) -> list:
    """첫 줄에 필드마다 최소 1개씩 들어가도록 limit을 나눈다(작은 필드는 전부, 남는 몫은 큰 필드에)."""
    shares = [0] * len(fields)
    remaining = limit
    order = sorted(range(len(fields)), key=lambda i: len(fields[i][1]))
    for pos, i in enumerate(order):
        share = max(remaining // (len(order) - pos), 1)
        shares[i] = min(len(fields[i][1]), share)
        remaining -= shares[i]
    return shares


def _build_lines(prefix: list, fields: list, head: list) -> str:
    """
    `prefix`(set ... rules "X") 뒤에 head·fields를 붙인 명령을 만든다.
    fields 값의 합이 SPLIT_THRESHOLD 이상이면 줄마다 값이 VALUES_PER_LINE개를 넘지 않게 나눈다.
    첫 줄에는 head(disabled/action/description/log)와 모든 필드를 최소 1개씩 넣는다 —
    뒷줄이 누락돼도 빠진 필드가 any로 생성되지 않게 하기 위함. 나머지 값은 다음 줄에 append한다.
    """
    total = sum(len(items) for _, items in fields)
    if total < SPLIT_THRESHOLD:
        body = list(head)
        for cli_name, items in fields:
            body += [cli_name, _format_items(items)]
        return " ".join(prefix + body)

    shares = _first_line_shares(fields, VALUES_PER_LINE)
    lines: list = [list(head)]
    for (cli_name, items), share in zip(fields, shares):
        lines[0] += [cli_name, _format_items(items[:share])]

    lines.append([])
    room = VALUES_PER_LINE
    for (cli_name, items), share in zip(fields, shares):
        i = share
        while i < len(items):
            if room == 0:
                lines.append([])
                room = VALUES_PER_LINE
            chunk = items[i:i + room]
            lines[-1] += [cli_name, _format_items(chunk)]
            room -= len(chunk)
            i += len(chunk)
    return "\n".join(" ".join(prefix + body) for body in lines if body)


def generate_policy_set_command(
    row: NewPolicyRow, vsys: Optional[str], defaults: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], Optional[str], Dict[str, int]]:
    """
    신규 정책 1건에 대한 `set rulebase security rules ...` 명령을 생성합니다.

    PAN-OS는 값이 아예 없는 필드를 허용하지 않으므로, 붙여넣은 데이터에 값이 없는
    다중값 필드/`log-end`/`log-setting`은 `defaults`(Settings > 정책 생성 기본값, 없으면 빈 dict)로 채운다.
    `log-setting`은 로그 포워딩 프로파일 미지정이 PAN-OS에서도 유효한 상태라, defaults에도 값이 없으면
    그냥 생략한다(강제 기본값 없음).

    Returns: (command, error, counts) — error가 있으면 command는 None.
    """
    if not row.rule_name.strip():
        return None, "rule_name이 비어 있습니다.", {}

    defaults = defaults or {}

    prefix = ["set"]
    if vsys:
        prefix += ["vsys", vsys]
    prefix += ["rulebase", "security", "rules", _quote_if_needed(row.rule_name.strip())]

    # disabled는 항상 명시(재활성화 누락 방지)
    head = ["disabled", "yes" if row.disabled else "no", "action", (row.rule_action or "allow").strip().lower()]

    fields: list = []
    counts: Dict[str, int] = {}
    for cli_name, field_name in _MULTI_VALUE_FIELDS:
        raw = getattr(row, field_name)
        items = _split_multi_value(raw)
        if not items:
            default_value = defaults.get(field_name, "").strip()
            if not default_value:
                continue
            items = _split_multi_value(default_value)
        counts[field_name] = len(items)
        fields.append((cli_name, items))

    if row.description.strip():
        head += ["description", _quote_if_needed(row.description.strip())]

    log_end = row.log_end.strip() or defaults.get("log_end", "").strip()
    if log_end:
        head += ["log-end", log_end.lower()]

    log_setting = row.log_setting.strip() or defaults.get("log_setting", "").strip()
    if log_setting:
        head += ["log-setting", _quote_if_needed(log_setting)]

    return _build_lines(prefix, fields, head), None, counts


_DELETE_FIELD_CLI_NAME = {name: cli for cli, name in _MULTI_VALUE_FIELDS}


def generate_field_append_command(rule_name: str, field_diffs: Dict[str, list], vsys: Optional[str]) -> Tuple[Optional[str], Optional[str], Dict[str, int]]:
    """
    기존 정책에 값을 append하는 `set rulebase security rules "X" <field> [...]` 명령을 생성합니다.
    diff의 added 토큰이 있는 필드만 포함하고, 없는 필드는 생략합니다("신규 생성"과 달리 기본값 강제 없음).
    """
    if not rule_name.strip():
        return None, "rule_name이 비어 있습니다.", {}

    prefix = ["set"]
    if vsys:
        prefix += ["vsys", vsys]
    prefix += ["rulebase", "security", "rules", _quote_if_needed(rule_name.strip())]

    fields: list = []
    counts: Dict[str, int] = {}
    for cli_name, field_name in _MULTI_VALUE_FIELDS:
        added = field_diffs.get(field_name, {}).get("added") if isinstance(field_diffs.get(field_name), dict) else None
        if not added:
            continue
        counts[field_name] = len(added)
        fields.append((cli_name, _split_multi_value(",".join(added))))

    if not fields:
        return None, "추가할 필드 값이 없습니다.", {}

    return _build_lines(prefix, fields, []), None, counts


def generate_field_delete_command(rule_name: str, field: str, value: str, vsys: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """
    기존 정책에서 값 1개를 제거하는 `delete rulebase security rules "X" <field> "<value>"` 명령을 생성합니다.
    PAN-OS의 delete는 한 번에 필드 1개·값 1개만 허용한다.
    """
    if not rule_name.strip():
        return None, "rule_name이 비어 있습니다."
    cli_name = _DELETE_FIELD_CLI_NAME.get(field)
    if not cli_name:
        return None, f"알 수 없는 필드입니다: {field}"
    if not value.strip():
        return None, "삭제할 값이 비어 있습니다."

    parts = ["delete"]
    if vsys:
        parts += ["vsys", vsys]
    parts += ["rulebase", "security", "rules", _quote_if_needed(rule_name.strip()), cli_name, _quote_if_needed(value.strip())]
    return " ".join(parts), None


def generate_rule_delete_command(rule_name: str, vsys: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """정책 전체를 삭제하는 `delete rulebase security rules "X"` 명령을 생성합니다."""
    if not rule_name.strip():
        return None, "rule_name이 비어 있습니다."
    parts = ["delete"]
    if vsys:
        parts += ["vsys", vsys]
    parts += ["rulebase", "security", "rules", _quote_if_needed(rule_name.strip())]
    return " ".join(parts), None


def generate_rule_disable_command(rule_name: str, disabled: bool, vsys: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """정책을 비활성화/활성화하는 `set rulebase security rules "X" disabled yes|no` 명령을 생성합니다."""
    if not rule_name.strip():
        return None, "rule_name이 비어 있습니다."
    parts = ["set"]
    if vsys:
        parts += ["vsys", vsys]
    parts += ["rulebase", "security", "rules", _quote_if_needed(rule_name.strip()), "disabled", "yes" if disabled else "no"]
    return " ".join(parts), None


def generate_move_command(rule_name: str, move_target: MoveTarget, reference_rule_name: Optional[str], vsys: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """`move rulebase security rules ...` 명령을 생성합니다."""
    if not rule_name.strip():
        return None, "rule_name이 비어 있습니다."

    parts = ["move"]
    if vsys:
        parts += ["vsys", vsys]
    parts += ["rulebase", "security", "rules", _quote_if_needed(rule_name.strip())]

    if move_target.position in ("top", "bottom"):
        parts.append(move_target.position)
    else:
        if not reference_rule_name:
            return None, "이동 기준 정책 이름을 확인할 수 없습니다."
        parts += [move_target.position, _quote_if_needed(reference_rule_name)]

    return " ".join(parts), None


def generate_address_object_command(obj: NewObjectSpec, vsys: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """`set address "<name>" ip-netmask|ip-range|fqdn <value>` 명령을 생성합니다."""
    if not obj.name.strip():
        return None, "오브젝트 이름이 비어 있습니다."
    if not obj.ip_address or not obj.ip_address.strip():
        return None, "주소 값(IP/CIDR/FQDN)이 비어 있습니다."

    parts = ["set"]
    if vsys:
        parts += ["vsys", vsys]
    parts += ["address", _quote_if_needed(obj.name.strip())]

    address_type = obj.address_type or "ip-mask"
    value = obj.ip_address.strip()
    if address_type == "ip-range":
        parts += ["ip-range", value]
    elif address_type == "fqdn":
        parts += ["fqdn", value]
    else:
        parts += ["ip-netmask", value]

    if obj.description.strip():
        parts += ["description", _quote_if_needed(obj.description.strip())]

    return " ".join(parts), None


def generate_service_object_command(obj: NewObjectSpec, vsys: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """`set service "<name>" protocol tcp|udp port <port>` 명령을 생성합니다."""
    if not obj.name.strip():
        return None, "오브젝트 이름이 비어 있습니다."
    protocol = (obj.protocol or "").strip().lower()
    if protocol not in ("tcp", "udp"):
        return None, "protocol은 tcp 또는 udp만 지원합니다."
    if not obj.port or not obj.port.strip():
        return None, "포트 값이 비어 있습니다."

    parts = ["set"]
    if vsys:
        parts += ["vsys", vsys]
    parts += ["service", _quote_if_needed(obj.name.strip()), "protocol", protocol, "port", obj.port.strip()]

    if obj.description.strip():
        parts += ["description", _quote_if_needed(obj.description.strip())]

    return " ".join(parts), None
