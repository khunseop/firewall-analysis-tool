"""자동연장 판정의 신청 제목 [머리말] 제거.

설정 화면 기본값이 빈 문자열이라, 빈 정규식이 저장된 상태에서 '['로 시작하는 제목을 만나면
빈 매치가 반복돼 무한 루프에 빠졌다.
"""
import pytest

from app.services.deletion_workflow.core.config_manager import ConfigManager
from app.services.deletion_workflow.processors.auto_renewal_checker import AutoRenewalChecker


def _checker(pattern):
    cfg = {"policy_processing": {"aggregation": {"title_bracket_pattern": pattern}}}
    return AutoRenewalChecker(ConfigManager(config_dict=cfg))


@pytest.mark.parametrize("pattern", ["", "^", r"^\[?"])
def test_empty_matching_pattern_falls_back_to_default(pattern):
    assert _checker(pattern)._remove_bracket_prefix("[긴급][연장] 서버 접근") == "서버 접근"


def test_configured_pattern_is_used():
    assert _checker(r"^\(([^()]{1,8})\)")._remove_bracket_prefix("[긴급] 서버") == "[긴급] 서버"
    assert _checker(r"^\[([^\[\]]{1,2})\]")._remove_bracket_prefix("[긴급][연장요청] 서버") == "[연장요청] 서버"
