"""미참조 오브젝트 분석이 그룹 멤버를 따라가지 않고 비활성 정책을 무시해,
실제로 쓰이는 객체를 '미참조'로 보고하던 버그 회귀 테스트."""
import asyncio
from datetime import datetime

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models import NetworkGroup, NetworkObject, Policy, Service, ServiceGroup
from app.models.analysis import AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.device import Device
from app.services.analysis.unreferenced_objects import UnreferencedObjectsAnalyzer


def _policy(name, src, dst, svc, enable=True):
    return Policy(device_id=1, rule_name=name, source=src, destination=dst, service=svc,
                  action="allow", enable=enable, vsys="vsys1")


def _analyze():
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                db.add_all([NetworkObject(device_id=1, name=n, ip_address="10.0.0.1", type="ip-netmask")
                            for n in ["A", "B", "C", "D", "E"]])
                db.add_all([
                    NetworkGroup(device_id=1, name="G", members="A, G2"),   # 정책에서 사용, 중첩 그룹 포함
                    NetworkGroup(device_id=1, name="G2", members="B"),
                    NetworkGroup(device_id=1, name="UG", members="D"),      # 아무 정책도 안 씀
                    NetworkGroup(device_id=1, name="L1", members="L2"),     # 순환 참조(미사용)
                    NetworkGroup(device_id=1, name="L2", members="L1"),
                ])
                db.add_all([Service(device_id=1, name=n, protocol="tcp", port="80") for n in ["S1", "S2"]])
                db.add(ServiceGroup(device_id=1, name="SG", members="S1"))
                db.add_all([
                    _policy("p1", "G", "any", "SG"),
                    _policy("p2", "any", "C", "any", enable=False),         # 비활성 정책에서만 사용
                ])
                await db.flush()
                task = AnalysisTask(device_id=1, task_type=AnalysisTaskType.UNREFERENCED_OBJECTS,
                                    task_status=AnalysisTaskStatus.IN_PROGRESS, created_at=datetime(2026, 1, 1))
                db.add(task)
                await db.commit()
                results = await UnreferencedObjectsAnalyzer(db_session=db, task=task).analyze()
                return {(r["object_type"], r["object_name"]) for r in results}
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_group_members_and_disabled_policies_count_as_referenced():
    unreferenced = _analyze()
    assert unreferenced == {
        ("network_object", "D"),
        ("network_object", "E"),
        ("network_group", "UG"),
        ("network_group", "L1"),
        ("network_group", "L2"),
        ("service", "S2"),
    }
