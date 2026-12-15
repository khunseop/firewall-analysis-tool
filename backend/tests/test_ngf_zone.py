"""NGF 정책 멤버 존(숫자)을 이름으로 바꿔 from_zone/to_zone에 저장."""
from app.services.firewall.vendors.ngf import zone_names


def test_zone_names_dedup_in_order():
    assert zone_names([{"name": "a", "zone": 1}, {"name": "b", "zone": 1}]) == "INT"


def test_zone_names_unknown_value_kept_as_number():
    assert zone_names([{"zone": 2}, {"zone": 9}]) == "EXT,9"


def test_zone_names_all_codes():
    assert zone_names([{"zone": 3}, {"zone": 5}, {"zone": "1"}]) == "DMZ,ANY,INT"


def test_zone_names_empty_or_missing():
    assert zone_names([]) == ""
    assert zone_names(None) == ""
    assert zone_names([{"name": "a"}]) == ""
