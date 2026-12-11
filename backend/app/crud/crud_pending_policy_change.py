from typing import List, Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pending_policy_change import PendingPolicyChange
from app.schemas.pending_policy_change import PendingPolicyChangeCreate

"""
PendingPolicyChange 모델에 대한 CRUD 연산.
"""


async def get_by_device(db: AsyncSession, device_id: int) -> List[PendingPolicyChange]:
    result = await db.execute(
        select(PendingPolicyChange)
        .where(PendingPolicyChange.device_id == device_id)
        .order_by(PendingPolicyChange.id)
    )
    return list(result.scalars().all())


async def create(db: AsyncSession, device_id: int, obj_in: PendingPolicyChangeCreate, user_id: Optional[int]) -> PendingPolicyChange:
    db_obj = PendingPolicyChange(
        device_id=device_id,
        change_type=obj_in.change_type,
        target_policy_id=obj_in.target_policy_id,
        client_key=obj_in.client_key,
        payload=obj_in.payload,
        created_by_user_id=user_id,
    )
    db.add(db_obj)
    await db.commit()
    await db.refresh(db_obj)
    return db_obj


async def create_many(db: AsyncSession, device_id: int, objs_in: List[PendingPolicyChangeCreate], user_id: Optional[int]) -> List[PendingPolicyChange]:
    """여러 건을 요청 순서대로(id 오름차순) 한 트랜잭션에 저장한다 — 붙여넣은 정책 순서가 배치 순서가 된다."""
    db_objs = []
    for obj_in in objs_in:
        db_obj = PendingPolicyChange(
            device_id=device_id,
            change_type=obj_in.change_type,
            target_policy_id=obj_in.target_policy_id,
            client_key=obj_in.client_key,
            payload=obj_in.payload,
            created_by_user_id=user_id,
        )
        db.add(db_obj)
        await db.flush()  # 순서대로 id를 받는다
        db_objs.append(db_obj)
    await db.commit()
    return db_objs


async def get_by_id(db: AsyncSession, change_id: int) -> Optional[PendingPolicyChange]:
    result = await db.execute(select(PendingPolicyChange).where(PendingPolicyChange.id == change_id))
    return result.scalars().first()


async def update_payload(db: AsyncSession, db_obj: PendingPolicyChange, payload: dict) -> PendingPolicyChange:
    """기존 payload에 새 값을 merge한다(부분 갱신)."""
    db_obj.payload = {**db_obj.payload, **payload}
    db.add(db_obj)
    await db.commit()
    await db.refresh(db_obj)
    return db_obj


async def delete_by_id(db: AsyncSession, db_obj: PendingPolicyChange) -> None:
    await db.delete(db_obj)
    await db.commit()


async def delete_by_target_policy(db: AsyncSession, device_id: int, policy_id: int) -> int:
    """기존 정책 1건에 걸린 modify/delete/move/disable 대기중 변경사항을 모두 삭제한다."""
    result = await db.execute(
        delete(PendingPolicyChange).where(
            PendingPolicyChange.device_id == device_id,
            PendingPolicyChange.target_policy_id == policy_id,
        )
    )
    await db.commit()
    return result.rowcount or 0


async def clear_by_device(db: AsyncSession, device_id: int, user_id: Optional[int] = None) -> None:
    """장비의 대기중 변경을 지운다. user_id를 주면 그 사람이 만든 것만 지운다."""
    stmt = delete(PendingPolicyChange).where(PendingPolicyChange.device_id == device_id)
    if user_id is not None:
        stmt = stmt.where(PendingPolicyChange.created_by_user_id == user_id)
    await db.execute(stmt)
    await db.commit()
