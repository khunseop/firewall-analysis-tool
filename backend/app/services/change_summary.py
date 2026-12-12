"""정책 변경 요약 알림.

매일 아침(스케줄러) 지난 24시간의 변경 기록(change_logs)을 장비별로 세어 알림 하나로 남긴다.
마지막 사용일 갱신(hit_date_updated)은 변경이 아니므로 뺀다. 창 이전 기록이 하나도 없는 장비는
첫 동기화로 보고, 수집한 건수만 따로 적는다(전부 '추가'로 세면 요약이 의미 없어진다).
"""
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import get_kst_now
from app.models.change_log import ChangeLog
from app.models.device import Device

logger = logging.getLogger(__name__)

_ACTIONS = ("created", "updated", "deleted")
_ACTION_LABEL = {"created": "추가", "updated": "수정", "deleted": "삭제"}


ENABLED_KEY = "change_summary_enabled"
TIME_KEY = "change_summary_time"
DEFAULT_TIME = (8, 50)
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def parse_change_summary_schedule(enabled: Optional[str], time_value: Optional[str]) -> Optional[Tuple[int, int]]:
    """설정값 → 보낼 시각 (시, 분). 꺼져 있으면 None. 설정이 없거나 시각이 깨졌으면 기본 08:50."""
    if (enabled or "true").strip().lower() == "false":
        return None
    m = _TIME_RE.match((time_value or "").strip())
    return (int(m.group(1)), int(m.group(2))) if m else DEFAULT_TIME


def validate_change_summary_setting(key: str, value: str) -> Optional[str]:
    """변경 요약 설정값이 잘못됐으면 오류 문구, 괜찮거나 다른 설정이면 None."""
    if key == TIME_KEY and not _TIME_RE.match(value.strip()):
        return "시각은 00:00~23:59 사이의 HH:MM 형식으로 입력하세요."
    if key == ENABLED_KEY and value.strip().lower() not in ("true", "false"):
        return "true 또는 false만 쓸 수 있습니다."
    return None


async def load_change_summary_schedule(db: AsyncSession) -> Optional[Tuple[int, int]]:
    from app import crud

    enabled = await crud.settings.get_setting(db, ENABLED_KEY)
    time_value = await crud.settings.get_setting(db, TIME_KEY)
    return parse_change_summary_schedule(enabled.value if enabled else None, time_value.value if time_value else None)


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
