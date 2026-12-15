"""NGF 장비의 기존 객체 색인(마지막 동기화 기준). 배치파일에서 같은 값 객체를 재활용하는 데 쓴다."""
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.network_group import NetworkGroup
from app.models.network_object import NetworkObject
from app.models.service import Service
from app.models.service_group import ServiceGroup


def _type_of(literal: str) -> str:
    return "N" if ("/" in literal or "-" in literal) else "H"


@dataclass
class ObjectIndex:
    # (ip_start, ip_end, zone) → 이름 (같은 값이 여럿이면 이름순 첫 번째)
    addr: dict[tuple[int, int, str], str] = field(default_factory=dict)
    # 이름 → (값 리터럴, H|N, zone|None, ip_start, ip_end)
    addr_names: dict[str, tuple[str, str, Optional[str], Optional[int], Optional[int]]] = field(default_factory=dict)
    groups: set[str] = field(default_factory=set)
    # (protocol 소문자, port_start, port_end) → 이름
    services: dict[tuple[str, int, int], str] = field(default_factory=dict)
    # 이름 → (프로토콜 대문자, 포트 문자열)
    service_names: dict[str, tuple[str, str]] = field(default_factory=dict)
    service_groups: set[str] = field(default_factory=set)

    def add_address(self, name: str, value: str, zone: Optional[str], start: Optional[int], end: Optional[int]) -> None:
        self.addr_names[name] = (value, _type_of(value), zone, start, end)
        if zone and start is not None and end is not None:
            key = (start, end, zone)
            if key not in self.addr or name < self.addr[key]:
                self.addr[key] = name

    def add_service(self, name: str, protocol: str, port: str, start: Optional[int], end: Optional[int]) -> None:
        self.service_names[name] = ((protocol or "").upper(), port or "")
        if protocol and start is not None and end is not None:
            key = (protocol.lower(), start, end)
            if key not in self.services or name < self.services[key]:
                self.services[key] = name


async def load_object_index(db: AsyncSession, device_id: int) -> ObjectIndex:
    idx = ObjectIndex()
    rows = await db.execute(
        select(NetworkObject.name, NetworkObject.ip_address, NetworkObject.zone, NetworkObject.ip_start, NetworkObject.ip_end)
        .where(NetworkObject.device_id == device_id, NetworkObject.is_active.is_(True))
    )
    for name, value, zone, start, end in rows:
        idx.add_address(name, value or "", zone, start, end)
    idx.groups = set((await db.execute(
        select(NetworkGroup.name).where(NetworkGroup.device_id == device_id, NetworkGroup.is_active.is_(True))
    )).scalars())
    rows = await db.execute(
        select(Service.name, Service.protocol, Service.port, Service.port_start, Service.port_end)
        .where(Service.device_id == device_id, Service.is_active.is_(True))
    )
    for name, proto, port, start, end in rows:
        idx.add_service(name, proto or "", port or "", start, end)
    idx.service_groups = set((await db.execute(
        select(ServiceGroup.name).where(ServiceGroup.device_id == device_id, ServiceGroup.is_active.is_(True))
    )).scalars())
    return idx
