"""임시 정책 만료 분석.

정책 설명에서 만료일을 읽어, 이미 지났거나 기준 일수 안에 지나는 정책을 찾는다.
만료일은 삭제 워크플로우 설정의 신청 정보 규칙(RequestParser — 회사 신청서 형식)으로 먼저 읽고,
규칙에 맞지 않으면 설명의 흔한 표기에서 읽는다:
  기간 `2024-01-01~2024-12-31`(끝 날짜), `~2025-04-30`, `2025-01-31까지`, `만료: 2025-02-28`.
날짜 하나만 있는 설명은 등록일일 수 있어 만료일로 보지 않는다.
"""
import asyncio
import logging
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.executors import CPU_EXECUTOR
from app.core.time_utils import get_kst_now
from app.models import Policy
from app.services.deletion_workflow.core.config_manager import ConfigManager
from app.services.deletion_workflow.processors.request_parser import RequestParser

logger = logging.getLogger(__name__)

_D = r"(20\d{2})[-./]?(\d{2})[-./]?(\d{2})"
_PATTERNS = [
    re.compile(_D + r"\s*[~∼]\s*" + _D),                                       # 기간 → 끝 날짜
    re.compile(r"[~∼]\s*" + _D),                                               # ~날짜
    re.compile(_D + r"\s*까지"),                                               # 날짜까지
    re.compile(r"(?:만료|종료|\b(?:expire[sd]?|until|end)\b)\s*[:=]?\s*" + _D, re.I),  # 만료: 날짜
]


def _to_date(y: str, m: str, d: str) -> Optional[date]:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def find_end_date(text: Optional[str]) -> Optional[date]:
    """설명 글에서 만료일을 찾는다. 못 찾으면 None."""
    if not text:
        return None
    for pat in _PATTERNS:
        m = pat.search(text)
        if m:
            g = m.groups()
            return _to_date(*g[-3:])
    return None


def policy_dict(p: Policy) -> Dict[str, Any]:
    return {c.name: getattr(p, c.name) for c in Policy.__table__.columns}


class PolicyExpiryAnalyzer:
    def __init__(self, db: AsyncSession, task, days: int = 30, today: Optional[date] = None,
                 config_dict: Optional[dict] = None):
        self.db = db
        self.task = task
        self.device_id = task.device_id
        self.days = days
        self.today = today or get_kst_now().date()
        self.config_dict = config_dict

    async def _config(self) -> dict:
        if self.config_dict is not None:
            return self.config_dict
        from app.services.deletion_workflow.config_bridge import load_config_dict
        return await load_config_dict(self.db)

    async def analyze(self) -> List[Dict[str, Any]]:
        policies = (await self.db.execute(
            select(Policy).where(Policy.device_id == self.device_id, Policy.is_active == True)  # noqa: E712
            .order_by(Policy.vsys, Policy.seq)
        )).scalars().all()
        rows = [(policy_dict(p), p.rule_name, p.description) for p in policies]
        config = await self._config()
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(CPU_EXECUTOR, self._scan, rows, config)

    def _scan(self, rows, config) -> List[Dict[str, Any]]:
        parser = RequestParser(ConfigManager(config_dict=config))
        out = []
        for pd_, name, desc in rows:
            end, source = None, None
            parsed = parser.parse_request_info(name, desc).get("End Date")
            try:
                d = datetime.strptime(str(parsed), "%Y-%m-%d").date()
                if d.year > 1900:
                    end, source = d, "신청 정보"
            except ValueError:
                pass
            if end is None:
                end = find_end_date(desc)
                source = "설명" if end else None
            if end is None:
                continue
            left = (end - self.today).days
            if left > self.days:
                continue
            out.append({
                "policy_id": pd_["id"],
                "policy": pd_,
                "end_date": end.isoformat(),
                "days_left": left,
                "status": "만료됨" if left < 0 else ("오늘 만료" if left == 0 else f"{left}일 후 만료"),
                "date_source": source,
            })
        out.sort(key=lambda r: r["days_left"])
        logger.info("만료 정책 %d건 (기준 %d일)", len(out), self.days)
        return out
