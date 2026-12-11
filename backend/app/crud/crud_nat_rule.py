from typing import List

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.nat_rule import NatRule

_FIELDS = {c.name for c in NatRule.__table__.columns} - {"id", "device_id", "collected_at"}


async def replace_nat_rules(db: AsyncSession, device_id: int, rules: List[dict]) -> int:
    """장비의 NAT 목록을 통째로 바꾼다(커밋은 호출자). 넣은 건수를 돌려준다."""
    await db.execute(delete(NatRule).where(NatRule.device_id == device_id))
    if rules:
        await db.execute(insert(NatRule), [
            {"device_id": device_id, **{k: v for k, v in r.items() if k in _FIELDS}} for r in rules
        ])
    return len(rules)


async def get_nat_rules(db: AsyncSession, device_ids: List[int]) -> List[NatRule]:
    if not device_ids:
        return []
    rows = await db.execute(
        select(NatRule).where(NatRule.device_id.in_(device_ids))
        .order_by(NatRule.device_id, NatRule.vsys, NatRule.seq)
    )
    return list(rows.scalars().all())
