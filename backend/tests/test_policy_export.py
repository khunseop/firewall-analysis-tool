"""정책 서버 엑셀 내보내기 — 장비 여러 대·조건 없음처럼 화면에 띄우기엔 큰 결과를 브라우저를 거치지 않고 받는다.
열 구성은 정책 화면의 'Excel로 내보내기'와 같다."""
import asyncio
import io
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app import schemas
from app.db.session import Base
from app.models.device import Device
from app.models.policy import Policy
from app.services.policy_export import POLICY_EXPORT_COLUMNS, build_policy_export, policy_export_rows


def test_rows_match_screen_export_columns():
    p = SimpleNamespace(device_id=1, seq=3, rule_name="r1", action="allow", enable=False, source="a,b",
                        destination="any", service="tcp-80", user=None, security_profile=None, category=None,
                        description="d", last_hit_date=datetime(2026, 11, 30, 10, 0))
    [row] = policy_export_rows([p], {1: "FW-A"})
    assert list(row) == POLICY_EXPORT_COLUMNS
    assert row["장비명"] == "FW-A" and row["활성"] == "비활성" and row["사용자"] == ""
    assert row["마지막 사용일"] == "2026-11-30 10:00:00"


def test_build_export_runs_search_over_all_devices():
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                for i in (1, 2):
                    db.add(Device(id=i, name=f"FW-{i}", ip_address=f"10.0.0.{i}", vendor="mock", username="u", password="p"))
                await db.flush()
                for i in range(1, 5):
                    db.add(Policy(id=i, device_id=1 + i % 2, seq=i, rule_name=f"r{i}", action="allow", source="any",
                                  destination="any", service="any", is_active=True, enable=True))
                await db.commit()
                return await build_policy_export(db, schemas.PolicySearchRequest(device_ids=[1, 2]))
        finally:
            await engine.dispose()
    content = asyncio.run(main())
    df = pd.read_excel(io.BytesIO(content))
    assert list(df.columns) == POLICY_EXPORT_COLUMNS
    assert sorted(df["정책명"]) == ["r1", "r2", "r3", "r4"]
    assert set(df["장비명"]) == {"FW-1", "FW-2"}
