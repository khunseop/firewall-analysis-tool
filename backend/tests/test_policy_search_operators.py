"""정책 검색 연산자 통일 기준 — 모든 필드에서 같은 기호는 같은 뜻, '아님'은 negate 플래그.

- 텍스트: `=`(전체 일치) / `contains`(글자 포함). 목록 필드(객체명·애플리케이션·사용자)는 항목 단위.
- IP·서비스: `equals`(범위 정확히 같음) / `within`(입력 범위 안의 항목이 있음) /
  `overlaps`(겹침 — 더 넓은 대역·any 포함) / `only_within`(모든 항목이 범위 안).
- negate는 빈 값(NULL) 정책을 빼지 않는다.
"""
import asyncio
from datetime import datetime

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import schemas
from app.crud.crud_policy import search_policies
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.models.policy_members import PolicyAddressMember, PolicyServiceMember
from app.services.normalize import parse_ipv4_numeric

# id: 정책 속성
POLICIES = {
    1: dict(rule_name="web-01", application="Database, Streaming", user="kim", description="웹 서버", vsys="vsys1",
            action="allow", last_hit_date=datetime(2026, 11, 1)),
    2: dict(rule_name="web-010", application="Web", user=None, description=None, vsys=None,
            action="deny", last_hit_date=None),
    3: dict(rule_name="db-01", application="any", user="lee", description="DB", vsys="vsys2",
            action="allow", last_hit_date=datetime(2026, 1, 1)),
}
# 목적지 주소 멤버
DST = {
    1: ["10.1.1.5"],                      # /32 하나
    2: ["10.1.1.0/24", "192.168.0.1"],    # 입력을 감싸는 대역 + 바깥 IP
    3: ["any"],
}
# 서비스 멤버 (protocol, start, end)
SVC = {
    1: [("tcp", 443, 443)],
    2: [("tcp", 400, 500), ("udp", 53, 53)],
    3: [("any", 0, 65535)],
}


def _search(*leaves, join="AND"):
    nodes = [{"type": "LEAF", **leaf} for leaf in leaves]
    expr = nodes[0] if len(nodes) == 1 else {"type": join, "children": nodes}

    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                for pid, attrs in POLICIES.items():
                    db.add(Policy(id=pid, device_id=1, source="any", destination=", ".join(DST[pid]), service="x",
                                  is_active=True, **attrs))
                    for ip in DST[pid]:
                        if ip == "any":
                            continue  # 실제 인덱서처럼 주소 any는 멤버 행을 만들지 않는다
                        _, s, e = parse_ipv4_numeric(ip)
                        db.add(PolicyAddressMember(device_id=1, policy_id=pid, direction="destination",
                                                   token=ip, token_type="ipv4_range", ip_start=s, ip_end=e))
                    for proto, s, e in SVC[pid]:
                        db.add(PolicyServiceMember(device_id=1, policy_id=pid, token="x", token_type="proto_port",
                                                   protocol=proto, port_start=s, port_end=e))
                await db.commit()
                req = schemas.PolicySearchRequest(device_ids=[1], filter_expression=expr)
                return {p.id for p in await search_policies(db, req)}
        finally:
            await engine.dispose()
    return asyncio.run(main())


def L(field, operator, value="", negate=False):
    return {"field": field, "operator": operator, "value": value, "negate": negate}


# ─── 텍스트 ────────────────────────────────────────────────────────────────

def test_text_equals_and_contains():
    assert _search(L("rule_name", "equals", "web-01")) == {1}
    assert _search(L("rule_name", "contains", "web-01")) == {1, 2}


def test_list_field_equals_matches_single_item():
    assert _search(L("application", "equals", "database")) == {1}
    assert _search(L("application", "equals", "Data")) == set()
    assert _search(L("application", "contains", "Data")) == {1}


def test_negate_keeps_empty_values():
    # user가 비어 있는 2번은 'kim이 아님'에 해당한다
    assert _search(L("user", "equals", "kim", negate=True)) == {2, 3}
    assert _search(L("description", "contains", "서버", negate=True)) == {2, 3}
    assert _search(L("vsys", "equals", "vsys1", negate=True)) == {2, 3}


def test_action_negate():
    assert _search(L("action", "equals", "allow", negate=True)) == {2}


# ─── IP ────────────────────────────────────────────────────────────────────

def test_ip_operators():
    assert _search(L("dst_ip", "equals", "10.1.1.5")) == {1}
    assert _search(L("dst_ip", "overlaps", "10.1.1.5")) == {1, 2, 3}
    assert _search(L("dst_ip", "within", "10.1.0.0/16")) == {1, 2}
    assert _search(L("dst_ip", "only_within", "10.1.0.0/16")) == {1}


def test_ip_negate():
    assert _search(L("dst_ip", "overlaps", "10.1.1.5", negate=True)) == set()
    assert _search(L("dst_ip", "equals", "10.1.1.5", negate=True)) == {2, 3}


# ─── 서비스 ────────────────────────────────────────────────────────────────

def test_service_operators():
    assert _search(L("service", "equals", "tcp/443")) == {1}
    assert _search(L("service", "overlaps", "tcp/443")) == {1, 2, 3}
    assert _search(L("service", "within", "tcp/1-1024")) == {1, 2}
    assert _search(L("service", "only_within", "tcp/1-1024")) == {1}      # 2는 udp/53이 섞임
    assert _search(L("service", "overlaps", "udp/53")) == {2, 3}
    assert _search(L("service", "equals", "any")) == {3}


def test_service_non_port_value_is_ignored_not_name_matched():
    # 포트가 아닌 값은 서비스 객체명 필드로 찾는다 — 여기서는 조건 없음으로 취급
    assert _search(L("service", "overlaps", "svc-https")) == {1, 2, 3}


# ─── 마지막 매칭 ────────────────────────────────────────────────────────────

def test_last_hit_single_field():
    assert _search(L("last_hit", "gte", "2026-06-01")) == {1}
    assert _search(L("last_hit", "lte", "2026-06-01")) == {3}
    assert _search(L("last_hit", "is_empty")) == {2}


def test_legacy_negative_operators_still_accepted():
    """이전 버전 화면이 보낸 요청(≠/미포함)도 계속 동작한다."""
    assert _search(L("rule_name", "not_equals", "web-01")) == {2, 3}
    assert _search(L("rule_name", "not_contains", "web")) == {3}


# ─── 콤마 값 개수 ──────────────────────────────────────────────────────────
# 콤마 값을 OR로 한 줄로 이으면 SQLite 식 깊이 상한(1000)에 걸려 약 990개부터 검색이 실패했다.

def test_many_comma_values():
    n = 5000
    names = ", ".join(["web-01"] + [f"r{i}" for i in range(n)])
    assert _search(L("rule_name", "contains", names)) == {1, 2}
    assert _search(L("rule_name", "equals", names)) == {1}
    assert _search(L("application", "equals", ", ".join(["database"] + [f"a{i}" for i in range(n)]))) == {1}
    ips = ", ".join(["10.1.1.5"] + [f"172.{i // 256 % 256}.{i % 256}.1" for i in range(n)])
    assert _search(L("dst_ip", "equals", ips)) == {1}
    assert _search(L("dst_ip", "overlaps", ips)) == {1, 2, 3}
    svcs = ", ".join(["tcp/443"] + [f"udp/{i % 60000 + 1000}" for i in range(n)])
    assert _search(L("service", "equals", svcs)) == {1}


def test_negated_condition_matching_nothing_inside_or():
    # '아님' 조건에 맞는 정책이 하나도 없으면 그 조건은 '모두 참'이다. 예전에는 조건을 버려서
    # OR 안에서 결과가 오히려 줄었다 (web-010 OR (목적지 ≠ 172.16.0.1) → web-010만 나옴).
    assert _search(L("rule_name", "equals", "web-010"), L("dst_ip", "equals", "172.16.0.1", negate=True), join="OR") == {1, 2, 3}
    assert _search(L("rule_name", "equals", "web-010"), L("dst_ip", "equals", "잘못된값", negate=True), join="OR") == {1, 2, 3}
    assert _search(L("rule_name", "equals", "web-010"), L("dst_ip", "equals", "잘못된값"), join="OR") == {2}


def test_any_address_is_full_range():
    # 주소 any는 인덱스에 행이 없다 — 전체 범위로 보고 판정한다 (서비스 any와 같은 규칙)
    assert 3 in _search(L("dst_ip", "overlaps", "10.9.9.9"))
    assert 3 not in _search(L("dst_ip", "within", "10.0.0.0/8"))
    assert 3 in _search(L("dst_ip", "equals", "any"))
    assert 3 in _search(L("dst_ip", "equals", "0.0.0.0/0"))
    assert 3 in _search(L("dst_ip", "only_within", "0.0.0.0/0"))
    assert 3 not in _search(L("dst_ip", "overlaps", "10.9.9.9", negate=True))



def test_only_within_excludes_policy_that_also_has_any():
    # 목적지 '10.1.1.5, any' — any가 범위 밖이므로 '안에만 10.1.0.0/16'에 들면 안 된다
    DST[4], SVC[4] = ["10.1.1.5", "any"], [("tcp", 443, 443)]
    POLICIES[4] = dict(rule_name="mixed", application=None, user=None, description=None, vsys=None,
                       action="allow", last_hit_date=None)
    try:
        assert 4 not in _search(L("dst_ip", "only_within", "10.1.0.0/16"))
        assert 4 in _search(L("dst_ip", "only_within", "0.0.0.0/0"))
    finally:
        del DST[4], SVC[4], POLICIES[4]


def test_ip_covers_finds_objects_that_contain_the_input():
    """검색값 포함: 정책 항목이 검색값을 통째로 감싸면 나온다 (1.1.1.1 → 1.1.1.1-1.1.1.3 정책)."""
    assert _search(L("dst_ip", "covers", "10.1.1.5")) == {1, 2, 3}          # /32·/24·any 모두 감쌈
    assert _search(L("dst_ip", "covers", "10.1.1.0/25")) == {2, 3}         # 1(/32)은 더 좁음
    assert _search(L("dst_ip", "covers", "10.1.1.4-10.1.1.6")) == {2, 3}
    assert _search(L("dst_ip", "covers", "192.168.0.1")) == {2, 3}
    assert _search(L("dst_ip", "covers", "172.16.0.1, 192.168.0.1")) == {2, 3}   # 여러 값은 하나라도
    assert _search(L("dst_ip", "covers", "10.1.1.0/25", negate=True)) == {1}


def test_service_covers():
    assert _search(L("service", "covers", "tcp/443")) == {1, 2, 3}
    assert _search(L("service", "covers", "tcp/450")) == {2, 3}
    assert _search(L("service", "covers", "tcp/1-1024")) == {3}            # any 서비스만 감쌈
    assert _search(L("service", "covers", "udp/53")) == {2, 3}


def test_exclude_any_condition_removes_any_policies():
    """화면의 'any 객체 제외'가 붙이는 조건(같은 방향 객체명 = any, 제외)."""
    assert _search(L("dst_ip", "covers", "10.1.1.5"), L("dst_name", "equals", "any", negate=True)) == {1, 2}
    assert _search(L("dst_ip", "overlaps", "10.1.1.5"), L("dst_name", "equals", "any", negate=True)) == {1, 2}
