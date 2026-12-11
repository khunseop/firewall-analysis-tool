"""삭제 워크플로우 설정 저장소 — 설정의 유일한 원천(DB `settings`)과 검증·변경 이력을 담당한다.

- 현재 설정: settings 키 `deletion_workflow_config` (JSON)
- 변경 이력: settings 키 `deletion_workflow_config_history` — 저장된 버전 목록(최신순, 최대 HISTORY_LIMIT개)
- fpat.yaml: DB에 값이 없을 때 앱 시작 시 1회 가져오기만 하고, 이후 읽거나 쓰지 않는다.

처리 단계 코드는 설정 키를 그대로 읽으므로 키 구조는 바꾸지 않는다. 모르는 키(예전 구조 등)는 보존한다.
"""
import copy
import json
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud, schemas
from app.core.config import PROJECT_ROOT
from app.core.time_utils import get_kst_now

logger = logging.getLogger(__name__)

SETTINGS_KEY = "deletion_workflow_config"
HISTORY_KEY = "deletion_workflow_config_history"
HISTORY_LIMIT = 20
# 예전에 설정을 두던 파일 — DB에 값이 없을 때 앱 시작 시 1회만 가져온다
LEGACY_YAML_PATH = PROJECT_ROOT.parent / "fpat" / "fpat.yaml"
_DESCRIPTION = "정책 삭제 워크플로우 설정"
_HISTORY_DESCRIPTION = "정책 삭제 워크플로우 설정 변경 이력"

# 처리 단계 코드가 읽지 않는 예전(FPAT) 구조 키 — 보존은 하되 점검 경고로 알린다
LEGACY_KEYS = ("parsing_patterns", "application_info_column_mapping", "except_list", "file_naming.policy_version_format",
               "file_naming.final_version_suffix", "file_extensions.excel")

SECTION_LABELS = {
    "exceptions": "예외",
    "analysis_criteria": "분석 기준",
    "timeframes": "분석 기준",
    "policy_processing": "신청 정보·판정 기준",
    "columns": "공지 파일",
    "translated_columns": "공지 파일",
    "file_management": "파일·엑셀",
    "file_naming": "파일·엑셀",
    "file_extensions": "파일·엑셀",
    "excel_styles": "파일·엑셀",
}


class DeletionWorkflowConfigError(Exception):
    """저장된 설정을 읽을 수 없어 삭제 워크플로우를 실행할 수 없음."""


class ConfigValidationError(Exception):
    def __init__(self, errors: List[Dict[str, str]]):
        super().__init__(f"설정 값 오류 {len(errors)}건")
        self.errors = errors


def default_config() -> Dict[str, Any]:
    """처리 단계 코드가 읽는 모든 키와 기본값. 값은 각 처리 단계의 기본값과 같다."""
    return {
        "file_management": {
            "policy_version_format": "_v{version}",
            "final_version_suffix": "_vf",
            "default_extension": ".xlsx",
            "max_request_types": 5,
        },
        "file_naming": {"request_id_prefix": "GSAMS신청번호_"},
        "file_extensions": {"csv": ".csv"},
        "analysis_criteria": {"unused_threshold_days": 90},
        "timeframes": {"recent_policy_days": 90},
        "exceptions": {
            "request_ids": [],
            "policy_rules": [],
            "static_list": [],
            "duplicate_policies": [],
        },
        "policy_processing": {
            "request_parsing": {
                "gsams_3_pattern": "",
                "gsams_1_rulename_pattern": "",
                "gsams_1_user_pattern": "",
                "gsams_1_desc_pattern": "",
                "gsams_1_date_pattern": "",
            },
            "default_email_domain": "samsung.com",
            "analysis_markers": {
                "paloalto": {
                    "deny_standard_rule_name": "",
                    "infrastructure_prefixes": [],
                    "infrastructure_exception_label": "인프라정책",
                    "special_policy_label": "라인그룹정책",
                },
                "secui": {
                    "deny_standard_description_keyword": "",
                    "infrastructure_exception_label": "인프라정책",
                },
            },
            "aggregation": {
                "column_mapping": {},
                "final_columns": [],
                "email_domain_map": {},
                "title_bracket_pattern": r"^\[([^\[\]]{1,8})\]",
            },
        },
        "columns": {"all": [], "no_history": [], "date_columns": []},
        "translated_columns": {},
        "excel_styles": {"header_fill_color": "E0E0E0", "history_fill_color": "CCFFFF"},
    }


def deep_merge(base: dict, override: dict) -> dict:
    result = dict(base)
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def _get(cfg: dict, path: str, default: Any = None) -> Any:
    cur: Any = cfg
    for key in path.split("."):
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return cur


# 예전(FPAT) 정규식 키 → 지금 키
_LEGACY_PATTERN_KEYS = {
    "gsams3": "gsams_3_pattern",
    "gsams1_rulename": "gsams_1_rulename_pattern",
    "gsams1_user": "gsams_1_user_pattern",
    "gsams1_description": "gsams_1_desc_pattern",
    "gsams1_date": "gsams_1_date_pattern",
}


def upgrade_legacy(cfg: dict) -> dict:
    """예전 구조로만 채워진 값을 지금 키로 옮긴다. 지금 키에 값이 있으면 건드리지 않고, 예전 키는 보존한다.

    - parsing_patterns.<이름>.pattern → policy_processing.request_parsing.<키>
    - application_info_column_mapping {집계컬럼: [별칭...]} → aggregation.final_columns(키 순서) + column_mapping(별칭→집계컬럼)
    """
    request_parsing = _get(cfg, "policy_processing.request_parsing")
    legacy_patterns = cfg.get("parsing_patterns")
    if isinstance(request_parsing, dict) and isinstance(legacy_patterns, dict):
        for old, new in _LEGACY_PATTERN_KEYS.items():
            pattern = _get(legacy_patterns, f"{old}.pattern")
            if isinstance(pattern, str) and pattern and not request_parsing.get(new):
                request_parsing[new] = pattern

    aggregation = _get(cfg, "policy_processing.aggregation")
    legacy_columns = cfg.get("application_info_column_mapping")
    if isinstance(aggregation, dict) and isinstance(legacy_columns, dict) and legacy_columns \
            and not aggregation.get("final_columns"):
        aggregation["final_columns"] = list(legacy_columns.keys())
        if not aggregation.get("column_mapping"):
            mapping = {}
            for target, aliases in legacy_columns.items():
                for alias in aliases if isinstance(aliases, list) else []:
                    if isinstance(alias, str) and alias != target:
                        mapping.setdefault(alias, target)
            aggregation["column_mapping"] = mapping
    return cfg


# ── 로드 ──────────────────────────────────────────────────────

async def _read_json(db: AsyncSession, key: str):
    setting = await crud.settings.get_setting(db, key=key)
    if setting is None:
        return None, None
    return setting, setting.value


async def load_config(db: AsyncSession) -> Dict[str, Any]:
    """`{status, config, error}` — status: ok / missing(기본값) / corrupt(저장값 해석 불가, config는 기본값)."""
    _, raw = await _read_json(db, SETTINGS_KEY)
    if raw is None:
        return {"status": "missing", "config": default_config(), "error": None}
    try:
        stored = json.loads(raw)
    except (TypeError, ValueError) as e:
        return {"status": "corrupt", "config": default_config(), "error": f"JSON 해석 실패: {e}"}
    if not isinstance(stored, dict):
        return {"status": "corrupt", "config": default_config(), "error": "설정이 객체(dict) 형식이 아닙니다."}
    return {"status": "ok", "config": upgrade_legacy(deep_merge(default_config(), stored)), "error": None}


async def load_config_dict(db: AsyncSession) -> Dict[str, Any]:
    """실행용 설정. 저장값이 손상됐으면 기본값으로 대신하지 않고 실행을 멈춘다."""
    result = await load_config(db)
    if result["status"] == "corrupt":
        logger.error(f"삭제 워크플로우 설정 손상: {result['error']}")
        raise DeletionWorkflowConfigError(
            "삭제 워크플로우 설정을 읽을 수 없어 실행을 멈췄습니다. "
            "설정 → 삭제 워크플로우에서 최근 정상 버전으로 되돌리거나 다시 저장하세요. "
            f"({result['error']})"
        )
    return result["config"]


# ── 검증 ──────────────────────────────────────────────────────

_HEX = re.compile(r"^[0-9A-Fa-f]{6}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# (경로, 필요한 캡처 그룹 수) — request_parser가 쓰는 그룹 번호 기준
_REQUEST_PATTERNS = (
    ("policy_processing.request_parsing.gsams_3_pattern", 6),
    ("policy_processing.request_parsing.gsams_1_rulename_pattern", 1),
    ("policy_processing.request_parsing.gsams_1_user_pattern", 1),
    ("policy_processing.request_parsing.gsams_1_desc_pattern", 1),
    ("policy_processing.request_parsing.gsams_1_date_pattern", 0),
)


def _regex_error(pattern: Any, min_groups: int = 0) -> Optional[str]:
    if not isinstance(pattern, str):
        return "문자열이어야 합니다."
    try:
        compiled = re.compile(pattern)
    except re.error as e:
        return f"정규식 오류: {e}"
    if compiled.groups < min_groups:
        return f"괄호로 묶은 캡처 그룹이 {min_groups}개 이상 필요합니다 (현재 {compiled.groups}개)."
    return None


def _parse_date(value: Any) -> Optional[date]:
    if not isinstance(value, str) or not _DATE.match(value):
        raise ValueError
    return date.fromisoformat(value)


def validate_config(cfg: dict) -> List[Dict[str, str]]:
    """저장을 막아야 하는 오류 목록 `[{path, message}]`. 비어 있으면 저장 가능."""
    errors: List[Dict[str, str]] = []

    def err(path: str, message: str) -> None:
        errors.append({"path": path, "message": message})

    for path, groups in _REQUEST_PATTERNS:
        pattern = _get(cfg, path, "")
        if pattern:
            msg = _regex_error(pattern, groups)
            if msg:
                err(path, msg)

    path = "policy_processing.aggregation.title_bracket_pattern"
    pattern = _get(cfg, path, "")
    msg = _regex_error(pattern) if pattern else "비워 둘 수 없습니다."
    if not msg and re.match(pattern, ""):
        msg = "빈 문자열과 일치하면 안 됩니다 (예: ^\\[([^\\[\\]]{1,8})\\])."
    if msg:
        err(path, msg)

    for path, lo, hi in (("analysis_criteria.unused_threshold_days", 1, 3650),
                         ("timeframes.recent_policy_days", 1, 3650),
                         ("file_management.max_request_types", 1, 20)):
        v = _get(cfg, path)
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            err(path, f"{lo}~{hi} 사이의 정수여야 합니다.")

    for path in ("excel_styles.header_fill_color", "excel_styles.history_fill_color"):
        if not _HEX.match(str(_get(cfg, path, ""))):
            err(path, "6자리 16진수 색상이어야 합니다 (예: E0E0E0, # 없이).")

    for path in ("file_management.default_extension", "file_extensions.csv"):
        v = _get(cfg, path, "")
        if not isinstance(v, str) or not re.match(r"^\.\w+$", v):
            err(path, "'.'으로 시작하는 확장자여야 합니다 (예: .xlsx).")

    if "{version}" not in str(_get(cfg, "file_management.policy_version_format", "")):
        err("file_management.policy_version_format", "{version}을 포함해야 합니다 (예: _v{version}).")

    key_fields = {"request_ids": "id", "static_list": "name", "policy_rules": "pattern"}
    for category, key in key_fields.items():
        for i, item in enumerate(_get(cfg, f"exceptions.{category}", []) or []):
            base = f"exceptions.{category}.{i}"
            if isinstance(item, str):  # 예전 형식(문자열) 호환
                continue
            if not isinstance(item, dict):
                err(base, "항목 형식이 올바르지 않습니다.")
                continue
            value = str(item.get(key) or "").strip()
            if not value:
                err(f"{base}.{key}", "비워 둘 수 없습니다.")
            elif category == "policy_rules":
                msg = _regex_error(value)
                if msg:
                    err(f"{base}.{key}", msg)
            start = until = None
            for field in ("start", "until"):
                raw = item.get(field)
                if raw in (None, ""):
                    continue
                try:
                    parsed = _parse_date(raw)
                except ValueError:
                    err(f"{base}.{field}", "YYYY-MM-DD 형식의 날짜여야 합니다.")
                    continue
                if field == "start":
                    start = parsed
                else:
                    until = parsed
            if start and until and start > until:
                err(f"{base}.until", "종료일이 시작일보다 빠릅니다.")
    return errors


def config_warnings(cfg: dict) -> List[str]:
    """저장은 되지만 파이프라인이 기대대로 동작하지 않을 설정."""
    warnings: List[str] = []
    patterns = _get(cfg, "policy_processing.request_parsing", {}) or {}
    if not any(patterns.values()):
        warnings.append("신청 정보 인식 정규식이 모두 비어 있어 정책 설명에서 신청번호를 찾지 못합니다.")
    final_columns = _get(cfg, "policy_processing.aggregation.final_columns", []) or []
    missing = [c for c in ("REQUEST_ID", "REQUEST_STATUS") if c not in final_columns]
    if missing:
        warnings.append(f"신청 정보 집계의 최종 컬럼에 {', '.join(missing)}이(가) 없어 신청 정보 집계 단계가 실패합니다.")
    if not _get(cfg, "policy_processing.analysis_markers.paloalto.deny_standard_rule_name"):
        warnings.append("Palo Alto 표준 거부 정책명이 비어 있어 Palo Alto 예외 분류에서 거부 기준 정책을 찾지 못합니다.")
    if not _get(cfg, "policy_processing.analysis_markers.secui.deny_standard_description_keyword"):
        warnings.append("SECUI 거부 정책 키워드가 비어 있어 SECUI 예외 분류에서 거부 기준 정책을 찾지 못합니다.")
    legacy = [k for k in LEGACY_KEYS if _get(cfg, k) is not None]
    if legacy:
        warnings.append(f"지금 코드가 읽지 않는 예전 구조 항목이 있습니다(보존만 됨): {', '.join(legacy)}")
    return warnings


# ── 저장·이력 ──────────────────────────────────────────────────

def _changed_paths(old: Any, new: Any, prefix: str = "") -> List[str]:
    """두 설정에서 값이 다른 경로. 리스트는 통째로 비교한다."""
    if isinstance(old, dict) and isinstance(new, dict):
        paths: List[str] = []
        for key in list(old.keys()) + [k for k in new.keys() if k not in old]:
            sub = f"{prefix}.{key}" if prefix else str(key)
            paths.extend(_changed_paths(old.get(key), new.get(key), sub))
        return paths
    return [] if old == new else [prefix]


def _summary(old: dict, new: dict) -> List[str]:
    sections: List[str] = []
    for path in _changed_paths(old, new):
        top = path.split(".")[0]
        if top not in sections:
            sections.append(top)
    return sections


async def _write(db: AsyncSession, key: str, value: str, description: str) -> None:
    setting = await crud.settings.get_setting(db, key=key)
    if setting is None:
        await crud.settings.create_setting(db, schemas.SettingsCreate(key=key, value=value, description=description))
    else:
        await crud.settings.update_setting(db=db, db_obj=setting, obj_in=schemas.SettingsUpdate(value=value))


async def _read_history(db: AsyncSession) -> List[Dict[str, Any]]:
    _, raw = await _read_json(db, HISTORY_KEY)
    if not raw:
        return []
    try:
        history = json.loads(raw)
    except (TypeError, ValueError):
        logger.exception("삭제 워크플로우 설정 이력을 읽지 못해 새로 시작합니다.")
        return []
    return history if isinstance(history, list) else []


async def _store(db: AsyncSession, config: dict, saved_by: str, restored_from: Optional[int] = None) -> Dict[str, Any]:
    current = await load_config(db)
    history = await _read_history(db)
    version = (history[0]["version"] if history else 0) + 1
    entry = {
        "version": version,
        "saved_at": get_kst_now().isoformat(timespec="seconds"),
        "saved_by": saved_by,
        "summary": _summary(current["config"], config),
        "restored_from": restored_from,
        "config": config,
    }
    await _write(db, SETTINGS_KEY, json.dumps(config, ensure_ascii=False), _DESCRIPTION)
    await _write(db, HISTORY_KEY, json.dumps([entry] + history[: HISTORY_LIMIT - 1], ensure_ascii=False),
                 _HISTORY_DESCRIPTION)
    return {k: v for k, v in entry.items() if k != "config"}


async def save_config(db: AsyncSession, config: dict, saved_by: str) -> Dict[str, Any]:
    """검증을 통과한 설정을 저장하고 이력에 남긴다. 오류가 있으면 ConfigValidationError(아무것도 바꾸지 않음)."""
    if not isinstance(config, dict):
        raise ConfigValidationError([{"path": "", "message": "설정은 객체(dict) 형식이어야 합니다."}])
    merged = deep_merge(default_config(), config)
    errors = validate_config(merged)
    if errors:
        raise ConfigValidationError(errors)
    return await _store(db, merged, saved_by)


async def update_section(db: AsyncSession, path: List[str], value: Any, saved_by: str) -> Dict[str, Any]:
    """자동 반영(예: Task 15 중복정책 예외)용 — 한 항목만 바꾸고 나머지는 보존한다. 손상 시 덮어쓰지 않는다."""
    config = copy.deepcopy(await load_config_dict(db))
    target = config
    for key in path[:-1]:
        target = target.setdefault(key, {})
    target[path[-1]] = value
    return await _store(db, config, saved_by)


async def list_history(db: AsyncSession) -> List[Dict[str, Any]]:
    return [{k: v for k, v in h.items() if k != "config"} for h in await _read_history(db)]


async def get_version(db: AsyncSession, version: int) -> Dict[str, Any]:
    """그 버전의 설정과, 현재 설정 대비 바뀐 경로."""
    for h in await _read_history(db):
        if h.get("version") == version:
            current = await load_config(db)
            return {**h, "changed_paths": _changed_paths(h["config"], current["config"])}
    raise KeyError(version)


async def restore_version(db: AsyncSession, version: int, saved_by: str) -> Dict[str, Any]:
    target = await get_version(db, version)
    config = target["config"]
    errors = validate_config(config)
    if errors:
        raise ConfigValidationError(errors)
    return await _store(db, config, saved_by, restored_from=version)


# ── fpat.yaml 1회 가져오기 ─────────────────────────────────────

async def import_legacy_yaml(db: AsyncSession, yaml_path: Path) -> bool:
    """DB에 설정이 없고 fpat.yaml이 있으면 한 번 가져온다. 가져왔으면 True."""
    if await crud.settings.get_setting(db, key=SETTINGS_KEY) is not None:
        return False
    if not Path(yaml_path).is_file():
        return False
    try:
        data = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        logger.exception(f"fpat.yaml을 읽지 못해 가져오지 않았습니다: {yaml_path}")
        return False
    if not isinstance(data, dict):
        logger.error(f"fpat.yaml이 매핑 형식이 아니라 가져오지 않았습니다: {yaml_path}")
        return False
    await _store(db, deep_merge(default_config(), data), "fpat.yaml 가져오기")
    logger.info(f"fpat.yaml 설정을 DB로 가져왔습니다: {yaml_path}")
    return True
