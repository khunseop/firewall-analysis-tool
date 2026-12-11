"""정책 신청 사전 검토: 출발지·목적지·서비스를 넣으면 장비마다 그 트래픽을 통째로 포함하는
정책 중 가장 위(순서가 빠른) 정책을 찾는다. 없으면 일부만 겹치는 허용 정책을 참고로 보여 준다."""
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.models.policy_members import PolicyAddressMember, PolicyServiceMember
from app.services.normalize import parse_ipv4_numeric
from app.services.request_check import check_request


def _ip(v):
    return parse_ipv4_numeric(v)[1:]


def P(pid, dev, seq, src, dst, svc, action="allow", enable=True, src_txt=None, dst_txt=None,
      svc_txt=None, application="any", user="any"):
    """정책 1개와 인덱스 행. src/dst는 IP 문자열 목록('any'면 행 없음), svc는 (proto, start, end) 목록."""
    pol = Policy(id=pid, device_id=dev, seq=seq, rule_name=f"r{pid}", action=action, enable=enable,
                 source=src_txt or ",".join(src), destination=dst_txt or ",".join(dst),
                 service=svc_txt or ",".join(f"{p}/{s}" if s == e else f"{p}/{s}-{e}" for p, s, e in svc),
                 application=application, user=user, vsys="vsys1", is_active=True)
    rows = []
    for direction, vals in (("source", src), ("destination", dst)):
        for v in vals:
            if v == "any":
                continue
            s, e = _ip(v)
            rows.append(PolicyAddressMember(device_id=dev, policy_id=pid, direction=direction,
                                            token_type="ipv4_range", ip_start=s, ip_end=e))
    for proto, s, e in svc:
        rows.append(PolicyServiceMember(device_id=dev, policy_id=pid, token=f"{proto}/{s}",
                                        token_type="proto_port", protocol=proto, port_start=s, port_end=e))
    return [pol, *rows]


def _run(items, sources, destinations, services, device_ids=(1, 2)):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add_all([
                    Device(id=1, name="FW-A", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"),
                    Device(id=2, name="FW-B", ip_address="10.0.0.2", vendor="paloalto", username="u", password="p"),
                ])
                await db.flush()
                for it in items:
                    db.add_all(it)
                    await db.flush()
                await db.commit()
                return await check_request(db, list(device_ids), sources, destinations, services)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def _dev(result, device_id, combo=0):
    return next(r for r in result["combos"][combo]["results"] if r["device_id"] == device_id)


TCP443 = [("tcp", 443, 443)]


def test_first_covering_policy_by_order_and_count_of_later_ones():
    res = _run([
        P(1, 1, 20, ["10.1.0.0/16"], ["10.2.0.0/16"], TCP443),
        P(2, 1, 10, ["10.1.1.0/24"], ["10.2.2.2"], [("tcp", 1, 65535)]),
        P(3, 1, 5, ["10.9.9.9"], ["10.2.2.2"], TCP443),          # 출발지가 다름
    ], ["10.1.1.5"], ["10.2.2.2"], ["tcp/443"])
    r = _dev(res, 1)
    assert r["status"] == "allow"
    assert r["policy"]["rule_name"] == "r2"
    assert r["more_matches"] == 1
    assert _dev(res, 2)["status"] == "none"


def test_deny_above_allow_wins_and_disabled_is_skipped():
    res = _run([
        P(1, 1, 1, ["any"], ["10.2.2.2"], TCP443, action="deny", enable=False),
        P(2, 1, 2, ["any"], ["10.2.0.0/16"], TCP443, action="deny"),
        P(3, 1, 3, ["10.1.1.5"], ["10.2.2.2"], TCP443),
    ], ["10.1.1.5"], ["10.2.2.2"], ["tcp/443"])
    r = _dev(res, 1)
    assert r["status"] == "deny"
    assert r["policy"]["rule_name"] == "r2"


def test_any_service_covers_but_other_protocol_does_not():
    res = _run([
        P(1, 1, 1, ["10.1.1.5"], ["10.2.2.2"], [("udp", 443, 443)]),
        P(2, 2, 1, ["10.1.1.5"], ["any"], [("any", 0, 65535)], dst_txt="any"),
    ], ["10.1.1.5"], ["10.2.2.2"], ["tcp/443"])
    assert _dev(res, 1)["status"] == "none"
    assert _dev(res, 2)["policy"]["rule_name"] == "r2"


def test_partial_overlap_listed_only_when_nothing_covers():
    res = _run([
        P(1, 1, 1, ["10.1.1.5"], ["10.2.2.0/30"], TCP443),
    ], ["10.1.1.5"], ["10.2.2.0/24"], ["tcp/443"])
    r = _dev(res, 1)
    assert r["status"] == "none"
    assert [p["rule_name"] for p in r["partial"]] == ["r1"]


def test_combinations_and_empty_service_means_any():
    res = _run([
        P(1, 1, 1, ["any"], ["10.2.2.2"], [("any", 0, 65535)], svc_txt="any"),
    ], ["10.1.1.5", "10.1.1.6"], ["10.2.2.2"], [])
    assert len(res["combos"]) == 2
    assert res["combos"][0]["service"] == "any"
    assert all(_dev(res, 1, i)["status"] == "allow" for i in range(2))


def test_needs_check_reasons_for_application_and_user():
    res = _run([
        P(1, 1, 1, ["any"], ["any"], TCP443, application="ssl", user="domain\\kim"),
    ], ["10.1.1.5"], ["10.2.2.2"], ["tcp/443"])
    reasons = _dev(res, 1)["policy"]["needs_check"]
    assert any("애플리케이션" in x for x in reasons)
    assert any("사용자" in x for x in reasons)


def test_invalid_input_reported():
    res = _run([], ["not-an-ip"], ["10.2.2.2"], ["tcp/443"])
    assert res["combos"] == []
    assert res["invalid"] == ["not-an-ip"]
