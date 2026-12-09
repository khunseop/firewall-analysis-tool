"""사용이력 usage 시트: 한 번도 사용 안 된 정책(장비가 unused_days=99999로 알려줌)과
사용이력이 수집되지 않은 정책이 모두 빈칸이라 구분되지 않던 문제."""
import datetime
from types import SimpleNamespace

from app.services.deletion_workflow.export_service import usage_row


TODAY = datetime.date(2026, 12, 9)


def _p(last_hit=None, unused_days=None):
    return SimpleNamespace(vsys="vsys1", rule_name="r", last_hit_date=last_hit, unused_days=unused_days)


def test_used_policy():
    row = usage_row(_p(datetime.datetime(2026, 11, 30, 10, 0), 3), TODAY)
    assert row["Last Hit Date"] == "2026-11-30" and row["Unused Days"] == 9


def test_never_hit_policy_uses_sentinels():
    row = usage_row(_p(None, 99999), TODAY)
    assert row["Last Hit Date"] == "1900-01-01" and row["Unused Days"] == 99999


def test_not_collected_stays_blank():
    row = usage_row(_p(None, None), TODAY)
    assert row["Last Hit Date"] is None and row["Unused Days"] is None
