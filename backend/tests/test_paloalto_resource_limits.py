"""Palo Alto 리소스 한도(임계치) 파싱 — `show system state filter cfg.general.max*` 출력은
값이 10진수 또는 16진수(0x...)로 섞여 나온다. 16진수를 앞의 '0'만 읽어 0으로 저장하던 문제."""
from app.services.firewall.vendors.paloalto import parse_resource_limits

OUTPUT = """
admin@PA-FW> show system state filter cfg.general.max*
cfg.general.max-address: 0x9c40
cfg.general.max-address-group: 4000
cfg.general.max-policy-rule: 0X2710
cfg.general.max-service: 0x7d0
cfg.general.max-service-group: 0xfa0
cfg.general.max-zone: 0x200
admin@PA-FW>
"""


def test_decimal_and_hex_values():
    assert parse_resource_limits(OUTPUT) == {
        "network_object_threshold": 40000,
        "network_group_threshold": 4000,
        "policy_threshold": 10000,
        "service_threshold": 2000,
        "service_group_threshold": 4000,
    }


def test_unparsable_value_is_skipped_not_zero():
    assert parse_resource_limits("cfg.general.max-address: unknown\n") == {}
