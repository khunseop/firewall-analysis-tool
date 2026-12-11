"""임시 정책 만료 분석: 정책 설명에서 만료일을 읽어 지났거나 곧 지나는 정책을 찾는다.

만료일은 삭제 워크플로우 설정의 신청 정보 규칙(RequestParser)으로 먼저 읽고,
규칙에 안 맞으면 설명의 흔한 표기(기간 '~', '까지', '만료')에서 읽는다."""
import asyncio
from datetime import date
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.services.analysis.policy_expiry import PolicyExpiryAnalyzer, find_end_date


def test_range_takes_end_date():
    assert find_end_date("[2024-01-01~2024-12-31] 홍길동 요청") == date(2024, 12, 31)
    assert find_end_date("기간 20240101 ~ 20250630") == date(2025, 6, 30)
    assert find_end_date("2024.03.01∼2024.03.15 임시") == date(2024, 3, 15)


def test_until_and_expire_keywords():
    assert find_end_date("2025/01/31까지 허용") == date(2025, 1, 31)
    assert find_end_date("만료: 2025-02-28") == date(2025, 2, 28)
    assert find_end_date("expire 2025.03.31") == date(2025, 3, 31)
    assert find_end_date("~2025-04-30") == date(2025, 4, 30)


def test_lone_date_is_not_an_end_date():
    # 등록일일 수도 있는 날짜 하나만으로는 만료일로 보지 않는다
    assert find_end_date("2024-05-01 등록 웹서버") is None
    assert find_end_date(None) is None
    assert find_end_date("2024-13-45~2024-99-99") is None


def _analyze(policies, days=30, today=date(2025, 1, 15), config=None):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add(Device(id=1, name="FW", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
                await db.flush()
                db.add_all([Policy(device_id=1, seq=i, rule_name=f"r{i}", action="allow", source="any",
                                   destination="any", service="any", description=d, is_active=True, enable=True)
                            for i, d in enumerate(policies)])
                await db.commit()
                task = SimpleNamespace(id=1, device_id=1)
                analyzer = PolicyExpiryAnalyzer(db, task, days=days, today=today, config_dict=config or {})
                return await analyzer.analyze()
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_analyzer_returns_expired_and_soon_sorted():
    rows = _analyze([
        "2024-01-01~2024-12-31",     # 지남(15일 전)
        "2025-01-01~2025-02-01",     # 17일 후
        "2025-01-01~2025-06-30",     # 기준(30일) 밖
        "만료 없음",
    ])
    assert [r["policy"]["rule_name"] for r in rows] == ["r0", "r1"]
    assert rows[0]["status"] == "만료됨" and rows[0]["days_left"] == -15
    assert rows[1]["status"] == "17일 후 만료" and rows[1]["end_date"] == "2025-02-01"
    assert rows[1]["date_source"] == "설명"


def test_request_parser_pattern_used_first():
    cfg = {"policy_processing": {"request_parsing": {
        "gsams_3_pattern": r"^RS(\d+)_(\d{8})_(\d{8})_([^_]+)_([A-Za-z0-9v-]+)(?:_(\d+))?$"}}}
    rows = _analyze(["RS1_20240101_20250110_kim_F1"], config=cfg)
    assert rows[0]["end_date"] == "2025-01-10"
    assert rows[0]["date_source"] == "신청 정보"
