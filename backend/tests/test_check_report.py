"""정기 점검 보고서: 장비마다 분석별 '마지막 성공 결과'를 모아 엑셀 하나로 만든다(분석을 다시 돌리지 않음)."""
import asyncio
from datetime import datetime
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.analysis import AnalysisResult, AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.device import Device
from app.services.check_report import build_check_report, collect_report

POL = {"seq": 3, "rule_name": "r3", "action": "allow", "enable": True, "source": "any",
       "destination": "10.0.0.1", "service": "tcp/22", "description": "d"}


def T(tid, dev, ttype, status, when, rows):
    task = AnalysisTask(id=tid, device_id=dev, task_type=ttype, task_status=status,
                        created_at=when, completed_at=when)
    res = AnalysisResult(device_id=dev, analysis_type=ttype.value, task_id=tid, result_data=rows) if rows else None
    return [task] + ([res] if res else [])


def _run(items, fn):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                db.add_all([
                    Device(id=1, name="FW-A", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"),
                    Device(id=2, name="FW-B", ip_address="10.0.0.2", vendor="paloalto", username="u", password="p"),
                ])
                await db.flush()
                for it in items:
                    db.add_all(it)
                    await db.flush()
                await db.commit()
                return await fn(db, [1, 2])
        finally:
            await engine.dispose()
    return asyncio.run(main())


def ITEMS():
  return [
    # 과허용: 오래된 성공(무시) → 최신 성공 → 더 최신 실패(무시)
    T(1, 1, AnalysisTaskType.OVER_PERMISSIVE, AnalysisTaskStatus.SUCCESS, datetime(2026, 10, 1),
      [{"policy": POL, "risk_flags": ["출발지 any"]}] * 5),
    T(2, 1, AnalysisTaskType.OVER_PERMISSIVE, AnalysisTaskStatus.SUCCESS, datetime(2026, 12, 1),
      [{"policy": POL, "risk_flags": ["출발지 any"]}, {"policy": POL, "risk_flags": []}]),
    T(3, 1, AnalysisTaskType.OVER_PERMISSIVE, AnalysisTaskStatus.FAILURE, datetime(2026, 12, 5), None),
    # 미사용: 성공했지만 0건(결과 없음)
    T(4, 1, AnalysisTaskType.UNUSED, AnalysisTaskStatus.SUCCESS, datetime(2026, 12, 2), None),
    # 중복: 세트 수로 센다
    T(5, 2, AnalysisTaskType.REDUNDANCY, AnalysisTaskStatus.SUCCESS, datetime(2026, 12, 3),
      [{"set_number": 1, "type": "UPPER", "policy": POL}, {"set_number": 1, "type": "LOWER", "policy": POL}]),
]


def test_summary_uses_latest_success_and_counts_findings():
    rep = _run(ITEMS(), collect_report)
    a, b = rep["summary"]
    assert a["장비"] == "FW-A"
    assert a["과허용 정책"] == 1 and a["과허용 정책 실행일"] == "2026-12-01"
    assert a["미사용 정책"] == 0 and a["미사용 정책 실행일"] == "2026-12-02"
    assert a["중복 정책"] is None and a["중복 정책 실행일"] == "미실행"
    assert b["중복 정책"] == 1
    over = rep["sheets"]["과허용 정책"]
    assert len(over) == 1 and over[0]["판정"] == "출발지 any" and over[0]["정책명"] == "r3"
    assert [r["구분"] for r in rep["sheets"]["중복 정책"]] == ["상위", "하위"]


def test_xlsx_has_summary_guide_and_detail_sheets():
    data = _run(ITEMS(), build_check_report)
    wb = load_workbook(BytesIO(data))
    assert wb.sheetnames[0] == "요약"
    assert "과허용 정책" in wb.sheetnames and "안내" in wb.sheetnames
    assert wb["요약"]["A2"].value == "FW-A"
