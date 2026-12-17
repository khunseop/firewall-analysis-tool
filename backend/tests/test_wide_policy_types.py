"""Limits.from_dict 값 보정."""
from app.services.wide_policy.types import Limits


def test_limits_from_dict_clamps_bad_values_to_defaults():
    d = Limits()
    assert Limits.from_dict({"max_objects": 0, "max_split": 0, "auto_widen": "x"}) == d
    assert Limits.from_dict({"max_objects": 1, "max_split": 21}) == d
    assert Limits.from_dict({"max_objects": 100001, "max_split": "a"}) == d
    assert Limits.from_dict({"max_objects": True, "max_split": None, "auto_widen": 1}) == d
    assert Limits.from_dict({"max_objects": 2, "max_split": 20, "auto_widen": False}) == Limits(2, 20, False)


def test_limits_max_services_default_and_bounds():
    assert Limits().max_services == 60
    assert Limits.from_dict({"max_services": 0}).max_services == 60
    assert Limits.from_dict({"max_services": 1001}).max_services == 60
    assert Limits.from_dict({"max_services": 5}).max_services == 5


def test_scope_service_tokens_round_trip_and_legacy_default():
    from app.services.wide_policy.types import PolicyScope
    s = PolicyScope(service_tokens=["svc-grp-A"])
    assert PolicyScope.from_dict(s.to_dict()).service_tokens == ["svc-grp-A"]
    legacy = {k: v for k, v in s.to_dict().items() if k != "service_tokens"}
    assert PolicyScope.from_dict(legacy).service_tokens == []


def test_limits_class_c_default_on_and_bool_only():
    assert Limits().class_c is True
    assert Limits.from_dict({"class_c": False}).class_c is False
    assert Limits.from_dict({"class_c": "no"}).class_c is True
