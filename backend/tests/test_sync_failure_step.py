"""동기화 실패 시 장비에 남는 단계 문구: 어디까지 갔고 왜 실패했는지 보여야 한다('Failed'로 덮어쓰지 않음)."""
from app.services.sync.tasks import describe_sync_failure


def test_failure_keeps_last_step_and_reason():
    assert describe_sync_failure("정책 수집 중", TimeoutError("API 요청 시간 초과")) == \
        "정책 수집 중 실패: API 요청 시간 초과"


def test_failure_without_step_or_message():
    assert describe_sync_failure(None, RuntimeError("")) == "실패: RuntimeError"


def test_reason_is_first_line_and_truncated():
    text = describe_sync_failure("연결 중", ValueError("첫 줄\n" + "둘째 줄"))
    assert text == "연결 중 실패: 첫 줄"
    long = describe_sync_failure("연결 중", ValueError("x" * 500))
    assert len(long) <= len("연결 중 실패: ") + 150
