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
    OTHER_WELL_KNOWN,
    RANDOM_PORTS,
    SETTING_KEY,
    group_of,
    load_groups,
    validate_groups,
)
from app.services.wide_policy.types import Flow


def _flow(proto="tcp", port=80, app=""):
    return Flow("a", "b", 1, 2, proto, port, app)


def _g(name, services, apps=()):
    return {"name": name, "services": list(services), "applications": list(apps)}


def test_known_port_goes_to_its_group():
    assert group_of(_flow(port=443), DEFAULT_SERVICE_GROUPS, False) == "웹"


def test_unlisted_low_port_is_other_well_known():
    assert group_of(_flow(port=873), DEFAULT_SERVICE_GROUPS, False) == OTHER_WELL_KNOWN == "기타 잘 알려진 포트"


def test_boundary_1024_and_1025():
    assert group_of(_flow(port=1024), DEFAULT_SERVICE_GROUPS, False) == OTHER_WELL_KNOWN
    assert group_of(_flow(port=1025), DEFAULT_SERVICE_GROUPS, False) == RANDOM_PORTS


def test_high_unlisted_port_is_random():
    assert group_of(_flow(port=40000), DEFAULT_SERVICE_GROUPS, False) == "랜덤 포트"


def test_listed_high_port_stays_in_group():
    assert group_of(_flow(port=8443), DEFAULT_SERVICE_GROUPS, False) == "웹"


def test_protocol_matters():
    assert group_of(_flow(proto="udp", port=53), DEFAULT_SERVICE_GROUPS, False) == "DNS"
    assert group_of(_flow(proto="udp", port=80), DEFAULT_SERVICE_GROUPS, False) == OTHER_WELL_KNOWN


def test_by_application():
    assert group_of(_flow(app="ssl", port=9999), DEFAULT_SERVICE_GROUPS, True) == "웹"
    assert group_of(_flow(app="SSL", port=9999), DEFAULT_SERVICE_GROUPS, True) == "웹"
    assert group_of(_flow(app="custom-app"), DEFAULT_SERVICE_GROUPS, True) == OTHER_APPS == "기타 애플리케이션"


def test_by_application_empty_app_falls_back_to_port():
    assert group_of(_flow(port=443, app=""), DEFAULT_SERVICE_GROUPS, True) == "웹"
    assert group_of(_flow(port=40000, app=""), DEFAULT_SERVICE_GROUPS, True) == RANDOM_PORTS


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
    assert len(DEFAULT_SERVICE_GROUPS) == 21
    assert DEFAULT_SERVICE_GROUPS[0]["name"] == "웹"
    assert DEFAULT_SERVICE_GROUPS[0]["services"][:2] == ["tcp/80", "tcp/443"]
    assert DEFAULT_SERVICE_GROUPS[-1]["name"] == "백업·스토리지"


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


@pytest.mark.parametrize("name", ["기타 잘 알려진 포트", "랜덤 포트", " 기타 애플리케이션 "])
def test_validate_rejects_reserved_group_names(name):
    with pytest.raises(ValueError, match="예약된 이름"):
        validate_groups([_g(name, ["tcp/80"])])
