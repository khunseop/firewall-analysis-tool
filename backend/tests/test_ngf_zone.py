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


def test_object_zone_name():
    from app.services.firewall.vendors.ngf import object_zone_name
    assert object_zone_name(1) == "INT" and object_zone_name("3") == "DMZ"
    assert object_zone_name(9) == "9"
    assert object_zone_name(None) is None and object_zone_name("") is None


def test_export_network_objects_keeps_zone(monkeypatch):
    import pandas as pd
    from app.services.firewall.vendors.ngf import NGFCollector

    frames = {
        "host": pd.DataFrame([{"name": "h1", "ip_list": "10.1.1.1", "zone": 1}]),
        "network": pd.DataFrame([{"name": "n1", "ip_list_ip_info1": "10.2.0.0", "ip_list_ip_info2": "24", "zone": 2}]),
        "domain": pd.DataFrame([{"name": "d1", "dmn_name": "a.com"}]),
    }
    c = NGFCollector(hostname="h", ext_clnt_id="i", ext_clnt_secret="s")
    monkeypatch.setattr(c.client, "export_objects", lambda kind, use_session=True: frames[kind].copy())
    monkeypatch.setattr(c.client, "login", lambda: "t")
    monkeypatch.setattr(c.client, "logout", lambda: True)
    df = c.export_network_objects()
    zones = dict(zip(df["Name"], df["Zone"]))
    assert zones["h1"] == "INT" and zones["n1"] == "EXT" and pd.isna(zones["d1"])
