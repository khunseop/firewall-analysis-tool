"""원 정책 허용 범위 로드와 판정."""
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.models.policy_members import PolicyAddressMember, PolicyServiceMember
from app.models.service import Service
from app.models.service_group import ServiceGroup
from app.services.wide_policy.ipnum import ip_to_int
from app.services.wide_policy.scope import load_policy_scope, out_of_scope_reason
from app.services.wide_policy.types import Flow, PolicyScope

FULL = (0, 2**32 - 1)


def _scope(src=None, dst=None, svc=None, vendor="paloalto", svc_objects=(), svc_groups=(), **policy_kw):
    """src/dst: [(token, type, start, end)], svc: [(token, type, proto, ps, pe)]."""
    src = src if src is not None else [("any", "unknown", None, None)]
    dst = dst if dst is not None else [("any", "unknown", None, None)]
    svc = svc if svc is not None else [("any", "proto_port", "any", 0, 65535)]

    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(id=1, name="FW", ip_address="10.0.0.1", vendor=vendor, username="u", password="p"))
                await db.flush()
                # 서비스 필드는 인덱스 행의 토큰과 맞춘다(행 없는 토큰은 확인 불가로 잡힌다)
                kw = dict(device_id=1, rule_name="r1", action="allow", source="x", destination="y",
                          service=",".join(t for t, *_ in svc), is_active=True)
                kw.update(policy_kw)
                db.add(Policy(id=1, **kw))
                await db.flush()
                for d, rows in (("source", src), ("destination", dst)):
                    for t, tt, s, e in rows:
                        db.add(PolicyAddressMember(device_id=1, policy_id=1, direction=d, token=t,
                                                   token_type=tt, ip_start=s, ip_end=e))
                for t, tt, p, ps, pe in svc:
                    db.add(PolicyServiceMember(device_id=1, policy_id=1, token=t, token_type=tt,
                                               protocol=p, port_start=ps, port_end=pe))
                for name in svc_objects:
                    db.add(Service(device_id=1, name=name, protocol="tcp", port="80"))
                for name in svc_groups:
                    db.add(ServiceGroup(device_id=1, name=name, members=""))
                await db.commit()
                return await load_policy_scope(db, 1, vendor)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def _flow(src="10.1.1.1", dst="20.1.1.1", proto="tcp", port=443, app="", src_zone="", dst_zone=""):
    return Flow(src_zone, dst_zone, ip_to_int(src), ip_to_int(dst), proto, port, app)


def test_unknown_address_token_not_counted_as_allowed():
    s = _scope(src=[("10.0.0.0/8", "ipv4_range", 167772160, 184549375),
                    ("corp.example.com", "unknown", None, None)],
               svc=[("tcp/1-65535", "proto_port", "tcp", 1, 65535)])
    assert s.unknown_tokens == ["corp.example.com"]
    assert s.src == [(167772160, 184549375)]
    assert out_of_scope_reason(_flow(src="192.168.1.1"), s) == "출발지 범위 밖"
    assert out_of_scope_reason(_flow(src="10.1.1.1"), s) is None


def test_any_policy_allows_everything():
    s = _scope()
    assert s.src == [FULL] and s.dst == [FULL] and s.service_any and s.unknown_tokens == []
    assert out_of_scope_reason(_flow(src="1.2.3.4", dst="5.6.7.8", proto="udp", port=9999), s) is None


def test_only_unknown_tokens_means_empty_range():
    s = _scope(src=[("grp", "unknown", None, None)])
    assert s.src == [] and s.unknown_tokens == ["grp"]
    assert out_of_scope_reason(_flow(), s) == "출발지 범위 밖"


def test_destination_and_service_out_of_scope():
    s = _scope(dst=[("20.0.0.0/8", "ipv4_range", 335544320, 352321535)],
               svc=[("tcp/443", "proto_port", "tcp", 443, 443)])
    assert out_of_scope_reason(_flow(dst="30.1.1.1"), s) == "목적지 범위 밖"
    assert out_of_scope_reason(_flow(port=80), s) == "서비스 범위 밖"
    assert out_of_scope_reason(_flow(proto="udp", port=443), s) == "서비스 범위 밖"
    assert out_of_scope_reason(_flow(), s) is None


def test_application_not_in_list_is_out_of_scope():
    s = _scope(application="ssl,web-browsing")
    assert out_of_scope_reason(_flow(app="ssh"), s).startswith("애플리케이션 범위 밖")
    assert out_of_scope_reason(_flow(app="ssl"), s) is None
    assert out_of_scope_reason(_flow(app=""), s) == "애플리케이션 범위 밖(그룹·필터 소속인지 확인 필요)"


def test_application_any_is_none():
    assert _scope(application="any").applications is None
    assert _scope(application=None).applications is None


def test_app_default_skips_port_check():
    s = _scope(service="application-default", application="ssl",
               svc=[("tcp/443", "proto_port", "tcp", 443, 443)])
    assert s.app_default and out_of_scope_reason(_flow(app="ssl", port=8443), s) is None


def test_ngf_zones_are_ignored():
    s = _scope(vendor="ngf", from_zone="Z1", to_zone="Z2")
    assert s.from_zones is None and s.to_zones is None
    assert out_of_scope_reason(_flow(src_zone="X"), s) is None


def test_zone_mismatch_on_paloalto():
    s = _scope(from_zone="trust", to_zone="untrust")
    assert s.from_zones == {"trust"}
    assert out_of_scope_reason(_flow(src_zone="dmz", dst_zone="untrust"), s) == "존 범위 밖"
    assert out_of_scope_reason(_flow(src_zone="trust", dst_zone="dmz"), s) == "존 범위 밖"
    assert out_of_scope_reason(_flow(src_zone="trust", dst_zone="untrust"), s) is None
    assert out_of_scope_reason(_flow(src_zone="", dst_zone=""), s) is None


def test_user_and_log_setting_default_to_empty():
    s = _scope()
    assert s.user == "" and s.log_setting == "" and s.rule_name == "r1"
    s = _scope(user="alice", log_setting="end")
    assert s.user == "alice" and s.log_setting == "end"


def test_scope_dict_roundtrip():
    s = _scope(application="ssl,ssh", from_zone="a,b",
               svc=[("tcp/443", "proto_port", "tcp", 443, 443)])
    d = s.to_dict()
    assert d["applications"] == ["ssh", "ssl"] and d["to_zones"] is None
    assert PolicyScope.from_dict(d) == s


def test_predefined_service_without_members_is_unknown_and_not_allowed():
    # PA 기본 서비스(service-http 등)는 인덱서가 행을 만들지 않고 버린다 — 확인 불가 값으로 알린다.
    s = _scope(svc=[("tcp/8080", "proto_port", "tcp", 8080, 8080)],
               service="service-http,tcp/8080,application-default,svc-obj,svc-grp",
               svc_objects=["svc-obj"], svc_groups=["svc-grp"])
    assert s.unknown_tokens == ["service-http"]
    assert s.services == {"tcp": [(8080, 8080)]} and not s.service_any
    assert out_of_scope_reason(_flow(port=80), s) is None  # application-default
    s = _scope(svc=[("tcp/8080", "proto_port", "tcp", 8080, 8080)], service="service-http, service-https ,tcp/8080")
    assert s.unknown_tokens == ["service-http", "service-https"]
    assert out_of_scope_reason(_flow(port=80), s) == "서비스 범위 밖"


def test_any_service_token_is_not_unknown():
    s = _scope(service="any")
    assert s.unknown_tokens == [] and s.service_any


def _icmp(app="ping"):
    return Flow("", "", ip_to_int("10.1.1.1"), ip_to_int("20.1.1.1"), "icmp", 0, app)


def test_icmp_scope_follows_policy_service():
    from app.services.wide_policy.scope import SERVICE_OUT_OF_SCOPE
    full = [(0, 2**32 - 1)]
    assert out_of_scope_reason(_icmp(), PolicyScope(src=full, dst=full, service_any=True)) is None
    assert out_of_scope_reason(_icmp(), PolicyScope(src=full, dst=full, services={"icmp": [(0, 65535)]})) is None
    assert out_of_scope_reason(
        _icmp(), PolicyScope(src=full, dst=full, services={"tcp": [(1, 65535)]})) == SERVICE_OUT_OF_SCOPE
    ad = PolicyScope(src=full, dst=full, app_default=True, applications={"ping"})
    assert out_of_scope_reason(_icmp(), ad) is None
    assert out_of_scope_reason(_icmp("icmp"), ad) is not None  # 앱 범위 밖
