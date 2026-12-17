"""와이드 정책: 서비스 묶음 분류."""
import asyncio
import json

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.settings import Settings
from app.services.wide_policy.grouping import (
    DEFAULT_SERVICE_GROUPS,
    OTHER_APPS,
    OTHER_APPS_CODE,
    OTHER_SERVICES,
    OTHER_SERVICES_CODE,
    SETTING_KEY,
    code_of,
    group_of,
    load_groups,
    validate_groups,
)
from app.services.wide_policy.types import Flow


def _flow(proto="tcp", port=80, app=""):
    return Flow("a", "b", 1, 2, proto, port, app)


def _g(name, services, apps=(), code=None):
    return {"name": name, "code": code or f"C{abs(hash(name)) % 10**8}",
            "services": list(services), "applications": list(apps)}


def test_known_port_goes_to_its_group():
    assert group_of(_flow(port=443), DEFAULT_SERVICE_GROUPS, False) == "웹"


def test_unlisted_ports_low_and_high_are_other_services():
    assert group_of(_flow(port=873), DEFAULT_SERVICE_GROUPS, False) == OTHER_SERVICES == "기타 서비스"
    assert group_of(_flow(port=1024), DEFAULT_SERVICE_GROUPS, False) == OTHER_SERVICES
    assert group_of(_flow(port=1025), DEFAULT_SERVICE_GROUPS, False) == OTHER_SERVICES
    assert group_of(_flow(port=40000), DEFAULT_SERVICE_GROUPS, False) == OTHER_SERVICES


def test_listed_high_port_stays_in_group():
    assert group_of(_flow(port=8443), DEFAULT_SERVICE_GROUPS, False) == "웹"


def test_protocol_matters():
    assert group_of(_flow(proto="udp", port=53), DEFAULT_SERVICE_GROUPS, False) == "DNS"
    assert group_of(_flow(proto="udp", port=80), DEFAULT_SERVICE_GROUPS, False) == OTHER_SERVICES


def test_by_application():
    assert group_of(_flow(app="ssl", port=9999), DEFAULT_SERVICE_GROUPS, True) == "웹"
    assert group_of(_flow(app="SSL", port=9999), DEFAULT_SERVICE_GROUPS, True) == "웹"
    assert group_of(_flow(app="custom-app"), DEFAULT_SERVICE_GROUPS, True) == OTHER_APPS == "기타 애플리케이션"


def test_by_application_empty_app_falls_back_to_port():
    assert group_of(_flow(port=443, app=""), DEFAULT_SERVICE_GROUPS, True) == "웹"
    assert group_of(_flow(port=40000, app=""), DEFAULT_SERVICE_GROUPS, True) == OTHER_SERVICES


def test_range_service_matches():
    groups = [_g("R", ["tcp/7000-7010"])]
    assert group_of(_flow(port=7005), groups, False) == "R"


def test_validate_rejects_port_in_two_groups():
    with pytest.raises(ValueError):
        validate_groups([_g("A", ["tcp/80"]), _g("B", ["tcp/80"])])


def test_validate_rejects_overlapping_range():
    with pytest.raises(ValueError):
        validate_groups([_g("A", ["tcp/80-90"]), _g("B", ["tcp/85"])])


def test_validate_same_port_other_protocol_ok():
    validate_groups([_g("A", ["tcp/53"]), _g("B", ["udp/53"])])


@pytest.mark.parametrize("bad", ["http", "tcp/0", "tcp/65536", "icmp/80", "tcp/90-80", "tcp/", "tcp/a"])
def test_validate_rejects_bad_literal(bad):
    with pytest.raises(ValueError):
        validate_groups([_g("A", [bad])])


def test_validate_rejects_empty_and_duplicate_names():
    with pytest.raises(ValueError):
        validate_groups([_g("  ", ["tcp/80"])])
    with pytest.raises(ValueError):
        validate_groups([_g("A", ["tcp/80"]), _g("A", ["tcp/81"])])


def test_validate_error_names_group_in_korean():
    with pytest.raises(ValueError, match="묶음 'A'"):
        validate_groups([_g("A", ["bogus"])])


def test_default_groups_are_valid():
    validate_groups(DEFAULT_SERVICE_GROUPS)
    assert len(DEFAULT_SERVICE_GROUPS) == 22
    assert DEFAULT_SERVICE_GROUPS[0]["name"] == "웹"
    assert DEFAULT_SERVICE_GROUPS[0]["services"][:2] == ["tcp/80", "tcp/443"]
    assert DEFAULT_SERVICE_GROUPS[-1]["name"] == "ICMP"


def test_default_groups_have_codes():
    assert [g["code"] for g in DEFAULT_SERVICE_GROUPS] == [
        "Web", "Proxy", "WAS", "DB", "RemoteAccess", "FileShare", "FileTransfer", "DNS", "Mail", "NTP",
        "Monitoring", "LogCollection", "Auth", "WindowsMgmt", "DHCP", "MessageQueue", "SearchCache", "VPN",
        "Printer", "VoiceVideo", "Backup", "Icmp",
    ]


def test_validate_groups_requires_code():
    with pytest.raises(ValueError, match="영어 코드"):
        validate_groups([{"name": "A", "services": ["tcp/80"], "applications": []}])


@pytest.mark.parametrize("bad", ["웹", "a b", "x" * 31, "a.b"])
def test_validate_groups_rejects_bad_code(bad):
    with pytest.raises(ValueError, match="영어 코드"):
        validate_groups([_g("A", ["tcp/80"], code=bad)])


def test_validate_groups_rejects_duplicate_code_case_insensitive():
    with pytest.raises(ValueError, match="중복"):
        validate_groups([_g("A", ["tcp/80"], code="web"), _g("B", ["tcp/81"], code="Web")])


@pytest.mark.parametrize("code", ["OtherServices", "OtherApps"])
def test_validate_groups_rejects_reserved_code(code):
    with pytest.raises(ValueError, match="예약된 코드"):
        validate_groups([_g("A", ["tcp/80"], code=code)])


def test_code_of_groups_and_tails():
    groups = [_g("A", ["tcp/80"], code="Aaa")]
    assert code_of("A", groups) == "Aaa"
    assert code_of(OTHER_SERVICES, groups) == OTHER_SERVICES_CODE == "OtherServices"
    assert code_of(OTHER_APPS, groups) == OTHER_APPS_CODE == "OtherApps"


def test_load_groups_fills_missing_code():
    stored = [{"name": "웹", "services": ["tcp/80"], "applications": []},
              {"name": "사내앱", "services": ["tcp/1234"], "applications": []}]
    assert [g["code"] for g in _load(json.dumps(stored))] == ["Web", "Group2"]


def _load(value):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                if value is not None:
                    db.add(Settings(key=SETTING_KEY, value=value))
                    await db.commit()
                return await load_groups(db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_load_missing_returns_default():
    assert _load(None) == DEFAULT_SERVICE_GROUPS


def test_load_custom():
    custom = [_g("내묶음", ["tcp/1234"], ["foo"])]
    assert _load(json.dumps(custom)) == custom


def test_load_broken_json_returns_default():
    assert _load("{not json") == DEFAULT_SERVICE_GROUPS


def test_load_invalid_groups_returns_default():
    bad = [_g("A", ["tcp/80"]), _g("B", ["tcp/80"])]
    assert _load(json.dumps(bad)) == DEFAULT_SERVICE_GROUPS


@pytest.mark.parametrize("name", ["기타 서비스", " 기타 애플리케이션 "])
def test_validate_rejects_reserved_group_names(name):
    with pytest.raises(ValueError, match="예약된 이름"):
        validate_groups([_g(name, ["tcp/80"])])


def test_default_table_has_icmp_group_by_app():
    from app.services.wide_policy.grouping import icmp_groups, make_classifier
    g = next(g for g in DEFAULT_SERVICE_GROUPS if g["name"] == "ICMP")
    assert g["code"] == "Icmp" and g["services"] == ["icmp"]
    assert set(g["applications"]) == {"ping", "icmp", "traceroute"}
    assert icmp_groups(DEFAULT_SERVICE_GROUPS)["traceroute"] == "ICMP"
    for app in ("ping", "traceroute"):
        f = Flow("", "", 1, 2, "icmp", 0, app)
        for by_app in (False, True):
            assert group_of(f, DEFAULT_SERVICE_GROUPS, by_app) == "ICMP"
            assert make_classifier(DEFAULT_SERVICE_GROUPS, by_app)(f) == "ICMP"


def test_custom_icmp_groups_split_by_app():
    from app.services.wide_policy.grouping import icmp_groups, make_classifier
    groups = validate_groups([
        {"name": "핑", "code": "Ping", "services": ["icmp"], "applications": ["ping", "icmp"]},
        {"name": "경로추적", "code": "Trace", "services": ["icmp"], "applications": ["traceroute"]},
    ])
    assert icmp_groups(groups) == {"ping": "핑", "icmp": "핑", "traceroute": "경로추적"}
    assert make_classifier(groups, False)(Flow("", "", 1, 2, "icmp", 0, "traceroute")) == "경로추적"
    assert icmp_groups(validate_groups([])) == {}
    up = validate_groups([{"name": "핑", "code": "Ping", "services": [" ICMP "], "applications": ["Ping"]}])
    assert up[0]["services"] == ["icmp"] and icmp_groups(up) == {"ping": "핑"}


def test_icmp_group_validation():
    base = {"name": "핑", "code": "Ping", "services": ["icmp"], "applications": ["ping"]}
    with pytest.raises(ValueError, match="icmp"):
        validate_groups([{**base, "services": ["icmp", "tcp/7"]}])
    with pytest.raises(ValueError, match="애플리케이션"):
        validate_groups([{**base, "applications": []}])
    with pytest.raises(ValueError, match="ping"):
        validate_groups([base, {**base, "name": "핑2", "code": "Ping2"}])
