"""같은 장비에서 분석이 이미 돌고 있을 때 409 안내가 영어·ID만 보여주던 문제 — 누가 무엇을 돌리는지 한국어로."""
from datetime import datetime
from types import SimpleNamespace

from app.api.api_v1.endpoints.analysis import running_conflict_detail
from app.models.analysis import AnalysisTaskType


def test_message_names_user_type_and_start_time():
    task = SimpleNamespace(id=5, task_type=AnalysisTaskType.UNUSED, requested_by_username="kim",
                           started_at=datetime(2026, 12, 9, 14, 5))
    msg = running_conflict_detail(task)
    assert "kim님" in msg and "미사용 정책" in msg and "14:05" in msg


def test_message_without_user_or_start_time():
    task = SimpleNamespace(id=5, task_type=AnalysisTaskType.DELETION_WORKFLOW, requested_by_username=None, started_at=None)
    msg = running_conflict_detail(task)
    assert "삭제 워크플로우" in msg and "None" not in msg
