"""한 정책의 출발지와 목적지에 같은 객체가 있으면 사용 정책 수를 2로 세던 버그 회귀 테스트."""
from types import SimpleNamespace

from app.api.api_v1.endpoints.firewall_query import count_object_usage


def _row(src, dst, svc, device_id=1):
    return SimpleNamespace(device_id=device_id, source=src, destination=dst, service=svc)


def test_object_in_source_and_destination_counts_once_per_policy():
    rows = [_row("Host_1, Host_2", "Host_1", "tcp-80, tcp-80"), _row("Host_1", "any", "tcp-80")]
    counts = {(r["member_type"], r["name"]): r["policy_count"] for r in count_object_usage(rows)}
    assert counts[("address", "Host_1")] == 2
    assert counts[("address", "Host_2")] == 1
    assert counts[("service", "tcp-80")] == 2
