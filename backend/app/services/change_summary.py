"""정책 변경 요약 알림.

매일 아침(스케줄러) 지난 24시간의 변경 기록(change_logs)을 장비별로 세어 알림 하나로 남긴다.
마지막 사용일 갱신(hit_date_updated)은 변경이 아니므로 뺀다. 창 이전 기록이 하나도 없는 장비는
첫 동기화로 보고, 수집한 건수만 따로 적는다(전부 '추가'로 세면 요약이 의미 없어진다).
"""
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import get_kst_now
from app.models.change_log import ChangeLog
from app.models.device import Device

logger = logging.getLogger(__name__)

_ACTIONS = ("created", "updated", "deleted")
_ACTION_LABEL = {"created": "추가", "updated": "수정", "deleted": "삭제"}


async def build_change_summary(db: AsyncSession, since: datetime, until: datetime) -> Optional[dict]:
    rows = (await db.execute(
        select(ChangeLog.device_id, ChangeLog.data_type, ChangeLog.action, func.count())
        .where(ChangeLog.timestamp >= since, ChangeLog.timestamp < until, ChangeLog.action.in_(_ACTIONS))
        .group_by(ChangeLog.device_id, ChangeLog.data_type, ChangeLog.action)
    )).all()
    if not rows:
        return None

    counts = defaultdict(lambda: {"policy": defaultdict(int), "object": defaultdict(int)})
    for dev, dtype, action, n in rows:
        counts[dev]["policy" if dtype == "policies" else "object"][action] += n

    dev_ids = list(counts)
    earlier = set((await db.execute(
        select(ChangeLog.device_id).where(ChangeLog.device_id.in_(dev_ids), ChangeLog.timestamp < since).distinct()
    )).scalars().all())
    names = dict((await db.execute(select(Device.id, Device.name).where(Device.id.in_(dev_ids)))).all())

    total = defaultdict(int)
    lines = []
    changed = first = 0
    for dev in sorted(dev_ids, key=lambda d: names.get(d, str(d))):
        pol, obj = counts[dev]["policy"], counts[dev]["object"]
        name = names.get(dev, f"장비 {dev}")
        if dev not in earlier:
            first += 1
            lines.append(f"{name}: 첫 동기화 (정책 {pol['created']} · 객체 {obj['created']} 수집)")
            continue
        changed += 1
        for a in _ACTIONS:
            total[a] += pol[a]
        parts = [f"{_ACTION_LABEL[a]} {pol[a]}" for a in _ACTIONS if pol[a]]
        text = f"정책 {' · '.join(parts)}" if parts else ""
        obj_n = sum(obj.values())
        if obj_n:
            text = f"{text} · 객체 변경 {obj_n}" if text else f"객체 변경 {obj_n}"
        lines.append(f"{name}: {text}")

    heads = []
    if changed:
        heads.append(f"장비 {changed}대 (" + " · ".join(f"{_ACTION_LABEL[a]} {total[a]}" for a in _ACTIONS) + ")")
    if first:
        heads.append(f"첫 동기화 {first}대")
    return {
        "title": "정책 변경 요약 · " + " · ".join(heads),
        "message": "\n".join(lines),
    }


async def run_daily_change_summary():
    """스케줄러 진입점 — 지난 24시간 요약을 알림으로 남긴다. 변경이 없으면 남기지 않는다."""
    from app.db.session import SessionLocal
    from app.services.audit_log import log_activity

    until = get_kst_now()
    async with SessionLocal() as db:
        try:
            summary = await build_change_summary(db, until - timedelta(hours=24), until)
            if summary:
                await log_activity(db, title=summary["title"], message=summary["message"],
                                   type="info", category="change")
        except Exception:
            logger.exception("정책 변경 요약 알림 생성 실패")
