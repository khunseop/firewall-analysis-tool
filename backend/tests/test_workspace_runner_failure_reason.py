"""프로세서가 실패하면 'Task N 실행 실패'만 보여 이유를 알 수 없었다 — 프로세서가 남긴 경고/오류를 함께 보여준다."""
import logging

import pytest

from app.services.deletion_workflow.core import pipeline
from app.services.deletion_workflow.core.workspace_runner import WorkspaceRunner

_plog = logging.getLogger("app.services.deletion_workflow.processors.fake")


class _FailingProcessor:
    def __init__(self, config):
        pass

    def run(self, file_manager, **kwargs):
        _plog.info("시작")
        _plog.warning("추출할 신청 유형이 없습니다.")
        return False


def test_failure_message_includes_processor_reason(monkeypatch):
    monkeypatch.setattr(pipeline.TaskRegistry, "get_processor_info",
                        staticmethod(lambda task_id: {"class": _FailingProcessor, "kwargs": {}}))
    with pytest.raises(RuntimeError) as exc:
        WorkspaceRunner(config_dict={}).run_task(6, [b"x"], ["a.xlsx"])
    assert "Task 6 실행 실패" in str(exc.value)
    assert "추출할 신청 유형이 없습니다." in str(exc.value)


class _SilentFailingProcessor:
    def __init__(self, config):
        pass

    def run(self, file_manager, **kwargs):
        return False


def test_failure_without_logged_reason_names_input_files(monkeypatch):
    """프로세서가 이유를 남기지 않고 실패해도(입력 파일 부족 등) 받은 파일 이름은 보여준다."""
    monkeypatch.setattr(pipeline.TaskRegistry, "get_processor_info",
                        staticmethod(lambda task_id: {"class": _SilentFailingProcessor, "kwargs": {}}))
    with pytest.raises(RuntimeError) as exc:
        WorkspaceRunner(config_dict={}).run_task(5, [b"x"], ["policy.xlsx"])
    assert "Task 5 실행 실패" in str(exc.value)
    assert "policy.xlsx" in str(exc.value)
