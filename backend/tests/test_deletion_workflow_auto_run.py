"""삭제 워크플로우 자동실행이 서버에서 이어지는지(브라우저를 닫거나 새로고침해도 계속) 검증한다."""
import asyncio

import pytest

from app.services.deletion_workflow import auto_run


class _Env:
    """프로젝트 파일 상태와 단계 실행을 흉내 낸다. 단계가 성공하면 output_0 파일이 생긴다."""

    def __init__(self, files=(), fail_at=None):
        self.files = set(files)
        self.fail_at = fail_at
        self.ran = []

    async def files_of(self, project_id):
        return set(self.files)

    async def run_step(self, project_id, task_id, user_id, username):
        self.ran.append(task_id)
        if task_id == self.fail_at:
            return f"태스크 {task_id} 실패"
        self.files.add((task_id, "output_0"))
        return None


@pytest.fixture
def env(monkeypatch):
    def make(**kw):
        e = _Env(**kw)
        monkeypatch.setattr(auto_run, "_project_files", e.files_of)
        monkeypatch.setattr(auto_run, "_run_step", e.run_step)
        auto_run._states.clear()
        return e
    return make


def _run(project_id=1, from_task_id=None):
    asyncio.run(auto_run.run_auto(project_id, from_task_id, 1, "kim"))
    return auto_run.get_state(project_id)


def test_runs_until_required_upload_and_skips_done_and_optional(env):
    e = env(files={(2, "output_0")})          # 2는 이미 완료, 5는 MIS CSV 없음 → 건너뜀
    state = _run()
    assert e.ran == [3, 4, 6]                 # 7은 GSAMS 파일 필수 → 멈춤
    assert state["active"] is False
    assert state["blocked_task_id"] == 7
    assert state["error"] is None


def test_continues_after_upload_from_given_task(env):
    e = env(files={(7, "external_1")})
    state = _run(from_task_id=7)
    assert e.ran == [7, 8, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19]
    assert state["blocked_task_id"] is None and state["error"] is None


def test_stops_on_failure(env):
    e = env(fail_at=4)
    state = _run()
    assert e.ran == [2, 3, 4]
    assert state["error"] == "태스크 4 실패"
    assert state["failed_task_id"] == 4


def test_stop_request_ends_after_current_step(env):
    e = env()

    async def run_step(project_id, task_id, user_id, username):
        e.ran.append(task_id)
        auto_run.request_stop(project_id)
        e.files.add((task_id, "output_0"))
        return None

    auto_run._run_step = run_step  # monkeypatch fixture가 테스트 후 원복
    state = _run()
    assert e.ran == [2]
    assert state["stopped"] is True


def test_cannot_start_twice(env):
    env()
    auto_run._states[1] = {"active": True}
    with pytest.raises(auto_run.AutoRunAlreadyActive):
        auto_run.begin(1, "kim")


def test_vendor_exception_step_saved_as_11_counts_as_done(env):
    """SECUI 장비는 예외처리(10) 결과가 11번으로 저장된다 — 10을 다시 실행하지 않아야 한다."""
    done = {(t, "output_0") for t in [2, 3, 4, 6, 7, 8, 9]} | {(11, "output_0")}
    e = env(files=done)
    _run()
    assert 10 not in e.ran and e.ran[0] == 12
