"""중복 객체 분석: 값은 같은데 이름만 다른 객체를 묶는다.

- 주소 객체: 같은 IP 범위(숫자 범위가 없으면 값 글자 그대로 — FQDN 등)
- 서비스 객체: 같은 프로토콜 + 포트 범위
- 주소/서비스 그룹: 같은 멤버 집합(순서 무관)

이름마다 정책에서 직접 쓰인 횟수(policy_refs)를 붙여, 어느 이름을 남길지 고르는 데 쓴다.
"""
import logging
from collections import Counter, defaultdict
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NetworkGroup, NetworkObject, Policy, Service, ServiceGroup

logger = logging.getLogger(__name__)


def _members_key(members) -> tuple:
    return tuple(sorted({m.strip().lower() for m in (members or "").split(",") if m.strip()}))


def _addr_key(o: NetworkObject):
    if o.ip_start is not None and o.ip_end is not None:
        return ("range", o.ip_start, o.ip_end)
    return ("text", (o.ip_address or "").strip().lower())


def _addr_value(o: NetworkObject) -> str:
    return o.ip_address or ""


def _svc_key(s: Service):
    proto = (s.protocol or "").strip().lower()
    if s.port_start is not None and s.port_end is not None:
        return (proto, s.port_start, s.port_end)
    return (proto, (s.port or "").strip().lower())


def _svc_value(s: Service) -> str:
    return f"{(s.protocol or '').lower()}/{s.port}" if s.protocol else (s.port or "")


class DuplicateObjectsAnalyzer:
    def __init__(self, db: AsyncSession, task):
        self.db = db
        self.task = task
        self.device_id = task.device_id

    async def _active(self, model):
        return (await self.db.execute(
            select(model).where(model.device_id == self.device_id, model.is_active == True)  # noqa: E712
            .order_by(model.name)
        )).scalars().all()

    async def _policy_refs(self) -> Counter:
        rows = (await self.db.execute(
            select(Policy.source, Policy.destination, Policy.service)
            .where(Policy.device_id == self.device_id, Policy.is_active == True)  # noqa: E712
        )).all()
        refs: Counter = Counter()
        for row in rows:
            for field in row:
                for name in {n.strip() for n in (field or "").split(",") if n.strip()}:
                    refs[name] += 1
        return refs

    async def analyze(self) -> List[Dict[str, Any]]:
        kinds = [
            ("주소 객체", await self._active(NetworkObject), _addr_key, _addr_value),
            ("서비스 객체", await self._active(Service), _svc_key, _svc_value),
            ("주소 그룹", await self._active(NetworkGroup), lambda g: _members_key(g.members), lambda g: g.members or ""),
            ("서비스 그룹", await self._active(ServiceGroup), lambda g: _members_key(g.members), lambda g: g.members or ""),
        ]
        refs = await self._policy_refs()
        out: List[Dict[str, Any]] = []
        set_no = 0
        for kind, objs, key_fn, value_fn in kinds:
            groups = defaultdict(list)
            for o in objs:
                key = key_fn(o)
                if key and key != ("text", "") and key != ():
                    groups[key].append(o)
            for members in groups.values():
                if len({o.name for o in members}) < 2:
                    continue
                set_no += 1
                for o in members:
                    out.append({
                        "set_number": set_no,
                        "kind": kind,
                        "name": o.name,
                        "value": value_fn(o),
                        "same_count": len(members),
                        "policy_refs": refs.get(o.name, 0),
                        "description": getattr(o, "description", None),
                    })
        logger.info("중복 객체 세트 %d개", set_no)
        return out
