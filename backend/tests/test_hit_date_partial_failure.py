"""HA 장비 사용이력 수집에서 한쪽이 실패하면 반쪽 데이터만 저장되는데 알림이 없었다 — 실패를 호출부에 알린다."""
import asyncio
from types import SimpleNamespace

import pandas as pd

from app.services.sync import tasks


class _Main:
    def export_last_hit_date(self, vsys=None):
        return pd.DataFrame([{"vsys": "vsys1", "rule_name": "r1", "last_hit_date": "2026-12-01 00:00:00"}])


class _BrokenPeer:
    def connect(self):
        raise ConnectionError("peer unreachable")

    def disconnect(self):
        pass


def _device():
    return SimpleNamespace(name="fw", ha_peer_ip="192.0.2.2", use_ssh_for_last_hit_date=False,
                           ssh_hit_timeout=None, os_version=None, ssh_hit_command_mode=None)


def test_peer_failure_is_reported(monkeypatch):
    monkeypatch.setattr(tasks, "create_collector_from_device", lambda device, use_ha_ip=False: _BrokenPeer())
    failures: list = []

    async def run():
        return await tasks._collect_last_hit_date_parallel(
            _Main(), _device(), None, asyncio.get_running_loop(), failures=failures)

    df = asyncio.run(run())
    assert list(df["rule_name"]) == ["r1"]          # 메인 결과는 그대로 쓴다
    assert len(failures) == 1
    assert "HA" in failures[0] and "peer unreachable" in failures[0]


def test_no_failures_when_both_succeed(monkeypatch):
    class _Peer(_Main):
        def connect(self):
            pass

        def disconnect(self):
            pass

    monkeypatch.setattr(tasks, "create_collector_from_device", lambda device, use_ha_ip=False: _Peer())
    failures: list = []

    async def run():
        return await tasks._collect_last_hit_date_parallel(
            _Main(), _device(), None, asyncio.get_running_loop(), failures=failures)

    asyncio.run(run())
    assert failures == []
