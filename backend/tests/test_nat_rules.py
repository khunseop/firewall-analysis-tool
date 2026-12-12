"""NAT 정책 수집: Palo Alto 설정 XML에서 NAT 규칙을 읽고, 동기화 때 장비의 NAT 목록을 통째로 바꾼다."""
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.crud.crud_nat_rule import replace_nat_rules
from app.db.session import Base
from app.models.device import Device
from app.models.nat_rule import NatRule
from app.services.firewall.vendors.paloalto import parse_nat_rules

XML = """<response status="success"><result><config><devices><entry name="localhost.localdomain">
<vsys><entry name="vsys1"><rulebase><nat><rules>
  <entry name="outbound-snat">
    <from><member>trust</member></from><to><member>untrust</member></to>
    <source><member>10.0.0.0/8</member><member>grp-users</member></source>
    <destination><member>any</member></destination>
    <service>any</service>
    <to-interface>ethernet1/1</to-interface>
    <source-translation><dynamic-ip-and-port><interface-address>
      <interface>ethernet1/1</interface><ip>203.0.113.1/24</ip>
    </interface-address></dynamic-ip-and-port></source-translation>
  </entry>
  <entry name="web-dnat">
    <from><member>untrust</member></from><to><member>untrust</member></to>
    <source><member>any</member></source>
    <destination><member>203.0.113.10</member></destination>
    <service>service-https</service>
    <destination-translation><translated-address>10.1.1.10</translated-address>
      <translated-port>8443</translated-port></destination-translation>
    <disabled>yes</disabled>
    <description>웹 공개
2번째 줄</description>
  </entry>
  <entry name="static-bi">
    <from><member>dmz</member></from><to><member>untrust</member></to>
    <source><member>10.2.2.2</member></source><destination><member>any</member></destination>
    <service>any</service>
    <source-translation><static-ip><translated-address>203.0.113.20</translated-address>
      <bi-directional>yes</bi-directional></static-ip></source-translation>
  </entry>
  <entry name="pool">
    <from><member>trust</member></from><to><member>untrust</member></to>
    <source><member>any</member></source><destination><member>any</member></destination>
    <service>any</service>
    <source-translation><dynamic-ip><translated-address><member>pool-a</member><member>pool-b</member>
    </translated-address></dynamic-ip></source-translation>
  </entry>
</rules></nat></rulebase></entry></vsys></entry></devices></config></result></response>"""


def test_parse_palo_alto_nat_rules():
    rules = parse_nat_rules(XML)
    assert [r["rule_name"] for r in rules] == ["outbound-snat", "web-dnat", "static-bi", "pool"]
    snat, dnat, static, pool = rules
    assert snat["seq"] == 1 and snat["vsys"] == "vsys1" and snat["enable"] is True
    assert snat["from_zone"] == "trust" and snat["to_zone"] == "untrust"
    assert snat["source"] == "10.0.0.0/8,grp-users"
    assert snat["to_interface"] == "ethernet1/1"
    assert snat["src_translation_type"] == "dynamic-ip-and-port"
    assert snat["src_translated"] == "ethernet1/1 (203.0.113.1/24)"
    assert snat["dst_translated_address"] is None

    assert dnat["enable"] is False and dnat["service"] == "service-https"
    assert dnat["dst_translated_address"] == "10.1.1.10" and dnat["dst_translated_port"] == "8443"
    assert dnat["src_translation_type"] is None
    assert dnat["description"] == "웹 공개 2번째 줄"

    assert static["src_translation_type"] == "static-ip" and static["src_translated"] == "203.0.113.20"
    assert static["bidirectional"] is True
    assert pool["src_translated"] == "pool-a,pool-b" and pool["bidirectional"] is False


def test_replace_nat_rules_swaps_whole_device_list():
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add_all([
                    Device(id=1, name="A", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"),
                    Device(id=2, name="B", ip_address="10.0.0.2", vendor="paloalto", username="u", password="p"),
                ])
                await db.flush()
                rules = parse_nat_rules(XML)
                await replace_nat_rules(db, 1, rules)
                await replace_nat_rules(db, 2, rules[:1])
                await replace_nat_rules(db, 1, rules[1:2])
                await db.commit()
                rows = (await db.execute(select(NatRule.device_id, NatRule.rule_name).order_by(NatRule.id))).all()
                return [tuple(r) for r in rows]
        finally:
            await engine.dispose()
    assert asyncio.run(main()) == [(2, "outbound-snat"), (1, "web-dnat")]


def test_should_collect_nat_requires_device_setting_and_vendor_support():
    from types import SimpleNamespace

    from app.services.firewall.interface import FirewallInterface
    from app.services.sync.tasks import should_collect_nat

    class Supported:
        def export_nat_rules(self):
            return []

    class Unsupported:
        export_nat_rules = FirewallInterface.export_nat_rules

    on = SimpleNamespace(collect_nat_rules=True)
    off = SimpleNamespace(collect_nat_rules=False)
    unset = SimpleNamespace(collect_nat_rules=None)

    assert should_collect_nat(on, Supported()) is True
    assert should_collect_nat(off, Supported()) is False
    assert should_collect_nat(unset, Supported()) is False
    assert should_collect_nat(on, Unsupported()) is False
