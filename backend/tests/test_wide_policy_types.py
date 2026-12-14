"""Limits.from_dict 값 보정."""
from app.services.wide_policy.types import Limits


def test_limits_from_dict_clamps_bad_values_to_defaults():
    d = Limits()
    assert Limits.from_dict({"max_objects": 0, "max_split": 0, "auto_widen": "x"}) == d
    assert Limits.from_dict({"max_objects": 1, "max_split": 21}) == d
    assert Limits.from_dict({"max_objects": 100001, "max_split": "a"}) == d
    assert Limits.from_dict({"max_objects": True, "max_split": None, "auto_widen": 1}) == d
    assert Limits.from_dict({"max_objects": 2, "max_split": 20, "auto_widen": False}) == Limits(2, 20, False)
