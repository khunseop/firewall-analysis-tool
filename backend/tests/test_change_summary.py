"""매일 아침 지난 24시간의 정책·객체 변경을 장비별로 요약해 알림 하나로 남긴다."""
import asyncio
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.change_log import ChangeLog
from app.models.device import Device
from app.services.change_summary import build_change_summary

NOW = datetime(2026, 12, 12, 8, 50)


def C(dev, dtype, action, hours_ago, name="x"):
    return ChangeLog(device_id=dev, data_type=dtype, action=action, object_name=name,
                     timestamp=NOW - timedelta(hours=hours_ago))


def _run(logs):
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
                db.add_all(logs)
                await db.commit()
                return await build_change_summary(db, NOW - timedelta(hours=24), NOW)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def test_counts_per_device_and_ignores_hit_date_and_old_logs():
    s = _run([
        C(1, "policies", "created", 30), C(2, "policies", "created", 30),  # 창 밖(첫 동기화 아님 판정용)
        C(1, "policies", "created", 2), C(1, "policies", "created", 3),
        C(1, "policies", "deleted", 5),
        C(1, "policies", "hit_date_updated", 1),
        C(1, "network_objects", "updated", 4), C(1, "service_groups", "created", 4),
        C(2, "policies", "updated", 1),
    ])
    assert s["title"] == "정책 변경 요약 · 장비 2대 (추가 2 · 수정 1 · 삭제 1)"
    lines = s["message"].splitlines()
    assert lines[0] == "FW-A: 정책 추가 2 · 삭제 1 · 객체 변경 2"
    assert lines[1] == "FW-B: 정책 수정 1"


def test_first_sync_is_marked_not_counted_as_changes():
    s = _run([C(2, "policies", "created", 2), C(2, "policies", "updated", 2), C(2, "network_objects", "created", 2)])
    assert s["title"] == "정책 변경 요약 · 첫 동기화 1대"
    assert s["message"] == "FW-B: 첫 동기화 (정책 1 · 객체 1 수집)"


def test_title_mixes_changed_and_first_sync():
    s = _run([C(1, "policies", "created", 30), C(1, "policies", "deleted", 1), C(2, "policies", "created", 1)])
    assert s["title"] == "정책 변경 요약 · 장비 1대 (추가 0 · 수정 0 · 삭제 1) · 첫 동기화 1대"


def test_no_changes_no_summary():
    assert _run([C(1, "policies", "hit_date_updated", 1), C(1, "policies", "created", 30)]) is None


def test_change_summary_schedule_parsing():
    from app.services.change_summary import parse_change_summary_schedule

    assert parse_change_summary_schedule(None, None) == (8, 50)  # 설정이 없으면 기본 켜짐 08:50
    assert parse_change_summary_schedule("true", "07:05") == (7, 5)
    assert parse_change_summary_schedule("false", "07:05") is None
    assert parse_change_summary_schedule("true", "잘못된값") == (8, 50)  # 깨진 값이면 기본 시각


def test_change_summary_setting_validation():
    from app.services.change_summary import validate_change_summary_setting

    assert validate_change_summary_setting("change_summary_time", "23:59") is None
    assert validate_change_summary_setting("change_summary_time", "24:00")
    assert validate_change_summary_setting("change_summary_time", "8:50")
    assert validate_change_summary_setting("change_summary_enabled", "true") is None
    assert validate_change_summary_setting("change_summary_enabled", "yes")
    assert validate_change_summary_setting("sync_parallel_limit", "anything") is None


def test_apply_change_summary_schedule_adds_and_removes_job():
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    from app.services.scheduler import apply_change_summary_job

    async def main():
        sched = AsyncIOScheduler()
        sched.start(paused=True)
        apply_change_summary_job(sched, (7, 5))
        job = sched.get_job("daily_change_summary")
        assert job is not None
        assert str(job.trigger.fields[5]) == "7" and str(job.trigger.fields[6]) == "5"
        apply_change_summary_job(sched, None)
        assert sched.get_job("daily_change_summary") is None
        apply_change_summary_job(sched, None)  # 없는 상태에서 꺼도 오류 없음
        sched.shutdown(wait=False)

    asyncio.run(main())
