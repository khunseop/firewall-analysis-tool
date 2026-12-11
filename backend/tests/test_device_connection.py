"""장비 연결 테스트: 한국어 결과 메시지와 수집 전용 스레드 풀(IO_EXECUTOR) 사용 검증."""
import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.services import device_service
from app.services.firewall.exceptions import FirewallAuthenticationError, FirewallTimeoutError


class _FakeCollector:
    def __init__(self, connect_result=True, error=None):
        self.connect_result = connect_result
        self.error = error
        self.threads = []

    def connect(self):
        self.threads.append(threading.current_thread().name)
        if self.error:
            raise self.error
        return self.connect_result

    def disconnect(self):
        self.threads.append(threading.current_thread().name)
        return True


def _device(vendor="mock", password="pw"):
    return SimpleNamespace(vendor=vendor, password=password, ip_address="10.0.0.1", username="admin")


def _run_with(monkeypatch, collector, device=None):
    monkeypatch.setattr(
        device_service.FirewallCollectorFactory, "get_collector", staticmethod(lambda **kw: collector)
    )
    return asyncio.run(device_service.test_device_connection(device or _device()))


def test_success_message_is_korean_and_uses_io_executor(monkeypatch):
    collector = _FakeCollector()
    result = _run_with(monkeypatch, collector)
    assert result == {"status": "success", "message": "연결에 성공했습니다."}
    assert collector.threads and all(t.startswith("fat-io") for t in collector.threads)


def test_connect_false_gives_korean_failure(monkeypatch):
    result = _run_with(monkeypatch, _FakeCollector(connect_result=False))
    assert result == {"status": "failure", "message": "장비에 연결하지 못했습니다."}


@pytest.mark.parametrize("error, prefix", [
    (FirewallAuthenticationError("bad password"), "인증 실패: bad password"),
    (FirewallTimeoutError("no reply"), "응답 시간 초과: no reply"),
    (OSError("No route to host"), "연결 오류: No route to host"),
])
def test_errors_keep_reason_with_korean_prefix(monkeypatch, error, prefix):
    result = _run_with(monkeypatch, _FakeCollector(error=error))
    assert result == {"status": "failure", "message": prefix}


def test_undecryptable_password_tells_user_what_to_do(monkeypatch):
    result = _run_with(monkeypatch, _FakeCollector(), _device(vendor="paloalto", password="not-encrypted"))
    assert result["status"] == "failure"
    assert result["message"] == "저장된 비밀번호를 복호화하지 못했습니다. 장비 정보에서 비밀번호를 다시 입력하세요."
