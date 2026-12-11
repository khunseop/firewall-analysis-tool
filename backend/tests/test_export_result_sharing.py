"""직접 추출 결과를 요청자 외 다른 사용자도 받을 수 있어야 한다.

과거에는 첫 다운로드 직후 파일을 지우고 완료 작업을 30분만 목록에 보여, 요청자가 먼저 받으면
다른 사람(그리고 본인)은 다시 받을 수 없었다. 대신 보관 기간이 지난 파일을 정리한다.
"""
import asyncio
from datetime import timedelta

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.api.api_v1.endpoints import devices as ep
from app.db.session import Base
from app.models.export_task import ExportTask
from app.services.export.tasks import EXPORT_RESULT_RETENTION_DAYS, purge_expired_export_results


def _run(scenario):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                return await scenario(db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def _done_task(path, completed_at, user="kim"):
    return ExportTask(device_ids=[1], export_type="policies", status="success", progress_total=1,
                      result_file_path=str(path), result_filename="policies.xlsx",
                      requested_by_username=user, created_at=completed_at, completed_at=completed_at)


def test_download_keeps_file_for_other_users(tmp_path):
    path = tmp_path / "r.xlsx"
    path.write_bytes(b"x")

    async def scenario(db):
        db.add(_done_task(path, ep._now_kst()))
        await db.commit()
        first = await ep.download_export_task_result(1, db)
        second = await ep.download_export_task_result(1, db)
        return first, second

    first, second = _run(scenario)
    assert first.background is None and second.background is None
    assert path.exists()


def test_recent_completed_tasks_stay_listed_for_a_day(tmp_path):
    async def scenario(db):
        now = ep._now_kst()
        db.add(_done_task(tmp_path / "a.xlsx", now - timedelta(hours=23)))
        db.add(_done_task(tmp_path / "b.xlsx", now - timedelta(hours=25)))
        await db.commit()
        return [t.id for t in await ep.list_active_export_tasks(db)]

    assert _run(scenario) == [1]


def test_purge_removes_only_expired_result_files(tmp_path):
    old_file, new_file = tmp_path / "old.xlsx", tmp_path / "new.xlsx"
    old_file.write_bytes(b"o")
    new_file.write_bytes(b"n")

    async def scenario(db):
        now = ep._now_kst()
        db.add(_done_task(old_file, now - timedelta(days=EXPORT_RESULT_RETENTION_DAYS, hours=1)))
        db.add(_done_task(new_file, now - timedelta(days=EXPORT_RESULT_RETENTION_DAYS - 1)))
        await db.commit()
        purged = await purge_expired_export_results(db, now)
        old_task = await db.get(ExportTask, 1)
        return purged, old_task.result_file_path

    purged, old_path = _run(scenario)
    assert purged == 1
    assert not old_file.exists() and new_file.exists()
    assert old_path is None
