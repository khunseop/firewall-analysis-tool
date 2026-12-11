"""
Devices 페이지 "직접 추출"(단건/다건, 병합 포함)을 백그라운드에서 처리하는 오케스트레이터.

sync/tasks.py의 run_sync_all_orchestrator와 동일한 패턴(자체 SessionLocal 세션 + 단계별
상태 갱신 + WebSocket 브로드캐스트)을 따른다. 진행 상태는 ExportTask 테이블에 저장되고
websocket_manager를 통해 모든 클라이언트에 실시간 전파된다.
"""
import asyncio
import logging
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import select
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

from app import crud, models
from app.core.config import PROJECT_ROOT
from app.core.excel_safe import excel_safe
from app.core.executors import IO_EXECUTOR
from app.db.session import SessionLocal
from app.services.sync.collector import create_collector_from_device
from app.services.websocket_manager import websocket_manager

logger = logging.getLogger(__name__)

EXPORT_TYPE_LABEL = {"policies": "정책", "objects": "객체", "hit_dates": "사용이력"}
EXPORT_DIR = PROJECT_ROOT / "exports"
CANCELLED_MESSAGE = "사용자가 취소했습니다."
# 결과 파일은 요청자 외 다른 사용자도 받을 수 있도록 다운로드 후에도 남겨 두고, 이 기간이 지나면 정리한다.
EXPORT_RESULT_RETENTION_DAYS = 7


async def purge_expired_export_results(db, now: datetime) -> int:
    """보관 기간이 지난 직접 추출 결과 파일을 지우고 작업의 파일 경로를 비운다. 지운 건수를 반환."""
    cutoff = now - timedelta(days=EXPORT_RESULT_RETENTION_DAYS)
    result = await db.execute(
        select(models.ExportTask).where(
            models.ExportTask.completed_at < cutoff,
            models.ExportTask.result_file_path.is_not(None),
        )
    )
    tasks = result.scalars().all()
    for task in tasks:
        Path(task.result_file_path).unlink(missing_ok=True)
        task.result_file_path = None
    if tasks:
        await db.commit()
        logger.info(f"보관 기간({EXPORT_RESULT_RETENTION_DAYS}일)이 지난 직접 추출 결과 {len(tasks)}건을 정리했습니다.")
    return len(tasks)


async def cancel_export_task(task_id: int) -> bool:
    """진행 중인 추출 작업을 취소한다. 이미 끝난 작업이면 아무 것도 하지 않고 False를 반환한다.

    실행 중인 백그라운드 태스크를 강제 종료하지는 않는다(장비 접속 중인 네트워크 호출을
    안전하게 즉시 끊을 방법이 없음) — 대신 DB 상태를 먼저 failure로 바꿔 UI가 즉시
    반응하게 하고, 실행 루프(run_export_task)가 다음 장비로 넘어가기 전 이 상태를
    확인해 스스로 멈추게 한다(협조적 취소).
    """
    async with SessionLocal() as db:
        task = await db.get(models.ExportTask, task_id)
        if not task or task.status not in ("pending", "in_progress"):
            return False
    await _update_export_task(task_id, status="failure", error_message=CANCELLED_MESSAGE)
    return True


async def _is_cancelled(task_id: int) -> bool:
    async with SessionLocal() as db:
        task = await db.get(models.ExportTask, task_id)
        return bool(task and task.status == "failure" and task.error_message == CANCELLED_MESSAGE)

_HEADER_FILL = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
_HEADER_ALIGN = Alignment(horizontal="center", vertical="center")

_POLICY_COL_MAP = {
    "vsys": "VSYS",
    "seq": "#",
    "rule_name": "정책명",
    "enable": "활성",
    "action": "액션",
    "source": "출발지",
    "destination": "목적지",
    "service": "서비스",
    "user": "사용자",
    "application": "애플리케이션",
    "security_profile": "보안 프로파일",
    "category": "카테고리",
    "description": "설명",
    "last_hit_date": "마지막 사용일",
}

_HIT_DATE_COL_MAP = {
    "vsys": "Vsys",
    "seq": "#",
    "rule_name": "Rule Name",
    "hit_count": "Hit Count",
    "first_hit_date": "First Hit Date",
    "last_hit_date": "Last Hit Date",
    "unused_days": "Unused Days",
}


def _normalize_hit_dates_df(df: pd.DataFrame) -> pd.DataFrame:
    """hit_dates 엑셀 컬럼을 deletion workflow 호환 이름으로 정규화한다.
    'Rule Name'/'Unused Days' 철자는 policy_usage_processor.py의 폴백 로직이
    정확히 이 이름을 찾으므로 절대 바꾸면 안 된다."""
    df = df.copy()
    cols_in_order = [c for c in ["vsys", "seq", "rule_name", "hit_count", "first_hit_date", "last_hit_date", "unused_days"] if c in df.columns]
    df = df[cols_in_order]
    return df.rename(columns={k: v for k, v in _HIT_DATE_COL_MAP.items() if k in df.columns})


def _now_kst() -> datetime:
    return datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)


def _write_df_to_ws(ws, df: pd.DataFrame) -> None:
    ws.append([excel_safe(c) for c in df.columns])
    for cell in ws[1]:
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = _HEADER_ALIGN
    ws.row_dimensions[1].height = 20
    for row in df.itertuples(index=False):
        ws.append([excel_safe(v) for v in row])
    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=8)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)


def _single_sheet_excel(df: pd.DataFrame, sheet_name: str) -> BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    _write_df_to_ws(ws, df)
    buf = BytesIO()
    wb.save(buf)
    return buf


def _multi_sheet_excel(sheets: dict[str, pd.DataFrame]) -> BytesIO:
    wb = Workbook()
    wb.remove(wb.active)
    for sheet_name, df in sheets.items():
        ws = wb.create_sheet(title=sheet_name)
        _write_df_to_ws(ws, df)
    buf = BytesIO()
    wb.save(buf)
    return buf


def _normalize_policy_df(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if "enable" in df.columns:
        df["enable"] = df["enable"].map(lambda v: "활성" if str(v).upper() == "Y" else "비활성")
    return df.rename(columns={k: v for k, v in _POLICY_COL_MAP.items() if k in df.columns})


def _normalize_object_dfs(
    net_obj: pd.DataFrame,
    net_grp: pd.DataFrame,
    svc_obj: pd.DataFrame,
    svc_grp: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    return {
        "주소객체": net_obj.rename(columns={"Name": "이름", "Type": "타입", "Value": "IP 주소"}),
        "주소그룹": net_grp.rename(columns={"Group Name": "이름", "Entry": "멤버"}),
        "서비스객체": svc_obj.rename(columns={"Name": "이름", "Protocol": "프로토콜", "Port": "포트"}),
        "서비스그룹": svc_grp.rename(columns={"Group Name": "이름", "Entry": "멤버"}),
    }


async def _collect_db_policies(db, device_id: int) -> pd.DataFrame:
    policies = await crud.policy.get_policies_by_device(db, device_id=device_id)
    rows = [{
        "vsys": p.vsys, "seq": p.seq, "rule_name": p.rule_name,
        "enable": "Y" if p.enable else "N", "action": p.action,
        "source": p.source, "destination": p.destination, "service": p.service,
        "user": p.user, "application": p.application, "security_profile": p.security_profile,
        "category": p.category, "description": p.description, "last_hit_date": p.last_hit_date,
    } for p in policies]
    return pd.DataFrame(rows)


async def _collect_db_objects(db, device_id: int) -> dict[str, pd.DataFrame]:
    net_objs = await crud.network_object.get_all_active_network_objects_by_device(db, device_id=device_id)
    net_grps = await crud.network_group.get_all_active_network_groups_by_device(db, device_id=device_id)
    svc_objs = await crud.service.get_all_active_services_by_device(db, device_id=device_id)
    svc_grps = await crud.service_group.get_all_active_service_groups_by_device(db, device_id=device_id)

    net_obj_df = pd.DataFrame([{"Name": o.name, "Type": o.type, "Value": o.ip_address} for o in net_objs])
    net_grp_df = pd.DataFrame([{"Group Name": g.name, "Entry": g.members} for g in net_grps])
    svc_obj_df = pd.DataFrame([{"Name": s.name, "Protocol": s.protocol, "Port": s.port} for s in svc_objs])
    svc_grp_df = pd.DataFrame([{"Group Name": g.name, "Entry": g.members} for g in svc_grps])
    return _normalize_object_dfs(net_obj_df, net_grp_df, svc_obj_df, svc_grp_df)


async def _enrich_hit_dates_with_seq(db, device_id: int, df: pd.DataFrame) -> pd.DataFrame:
    """SSH/API로 받아온 사용이력 결과에 이미 동기화된 Policy의 seq를 매칭해 붙이고
    (vsys, seq) 순으로 정렬한다. 장비 출력 자체엔 seq가 없어서 DB의 기존 정책과
    (vsys, rule_name)으로 조인한다. 매칭되는 정책이 없으면(신규 장비 등) seq 없이
    원래 순서를 유지한 채 정렬 시 뒤로 보낸다."""
    if df.empty:
        return df
    policies = await crud.policy.get_policies_by_device(db, device_id=device_id)
    seq_map = {
        (str(p.vsys or '').strip().lower(), str(p.rule_name or '').strip()): p.seq
        for p in policies
    }
    df = df.reset_index(drop=True).copy()
    df['seq'] = df.apply(
        lambda row: seq_map.get((str(row.get('vsys') or '').strip().lower(), str(row.get('rule_name') or '').strip())),
        axis=1,
    )
    df = df.sort_values(by=['vsys', 'seq'], na_position='last', kind='stable')
    return df.reset_index(drop=True)


async def _collect_db_hit_dates(db, device_id: int) -> pd.DataFrame:
    policies = await crud.policy.get_policies_by_device(db, device_id=device_id)
    policies = sorted(policies, key=lambda p: (p.vsys or '', p.seq if p.seq is not None else float('inf')))
    rows = [{
        "vsys": p.vsys, "seq": p.seq, "rule_name": p.rule_name, "hit_count": p.hit_count,
        "first_hit_date": p.first_hit_date, "last_hit_date": p.last_hit_date,
        "unused_days": p.unused_days,
    } for p in policies]
    return pd.DataFrame(rows)


WARNING_SHEET_NAME = "수집 경고"


def _err_text(e: BaseException) -> str:
    if isinstance(e, asyncio.TimeoutError):
        return "타임아웃"
    return str(e).splitlines()[0][:200] if str(e) else type(e).__name__


async def _collect_hit_dates(
    device: models.Device,
    use_ssh: bool,
    loop: asyncio.AbstractEventLoop,
    timeout: int,
    ssh_command_mode: str | None = None,
) -> tuple[pd.DataFrame, str | None]:
    """(결과, 경고) 반환. 주 장비/HA 중 한쪽만 성공해도 수집된 결과를 돌려주고 경고로 표시한다.
    양쪽 모두 실패한 경우에만 예외를 던진다."""
    async def _collect_main() -> pd.DataFrame:
        # 연결 실패도 주 장비 실패로 취급해야 HA Peer 결과를 살릴 수 있으므로 여기서 직접 연결한다.
        collector = create_collector_from_device(device)
        try:
            await asyncio.wait_for(loop.run_in_executor(IO_EXECUTOR, collector.connect), timeout=min(timeout, 60))

            def _method():
                if use_ssh:
                    return collector.export_last_hit_date_ssh(timeout=timeout, os_version=device.os_version, command_mode=ssh_command_mode)
                return collector.export_last_hit_date()

            return await asyncio.wait_for(loop.run_in_executor(IO_EXECUTOR, _method), timeout=timeout)
        finally:
            try:
                await loop.run_in_executor(IO_EXECUTOR, collector.disconnect)
            except Exception:
                pass

    async def _collect_ha() -> pd.DataFrame | None:
        # HA peer 수집 실패는 주 장비 결과를 막지 않는다.
        ha_collector = create_collector_from_device(device, use_ha_ip=True)
        try:
            await loop.run_in_executor(IO_EXECUTOR, ha_collector.connect)

            def _ha_method():
                if use_ssh:
                    return ha_collector.export_last_hit_date_ssh(timeout=timeout, os_version=device.os_version, command_mode=ssh_command_mode)
                return ha_collector.export_last_hit_date()

            return await loop.run_in_executor(IO_EXECUTOR, _ha_method)
        except Exception as e:
            logger.warning(f"HA peer hit_date 수집 실패 ({device.ha_peer_ip}): {e}")
            raise
        finally:
            try:
                await loop.run_in_executor(IO_EXECUTOR, ha_collector.disconnect)
            except Exception:
                pass

    if not device.ha_peer_ip:
        return await _collect_main(), None

    # 주 장비와 HA peer는 서로 독립이므로 동시에 수집한다 (순차면 최악 timeout×2).
    main_res, ha_res = await asyncio.gather(_collect_main(), _collect_ha(), return_exceptions=True)
    main_err = main_res if isinstance(main_res, BaseException) else None
    ha_err = ha_res if isinstance(ha_res, BaseException) else None
    if main_err and ha_err:
        raise main_err
    if main_err:
        warning = f"주 장비 수집 실패({_err_text(main_err)}) — HA Peer({device.ha_peer_ip}) 결과만 포함"
        return ha_res, warning
    main_df = main_res
    warning = f"HA Peer({device.ha_peer_ip}) 수집 실패({_err_text(ha_err)}) — 주 장비 결과만 포함" if ha_err else None
    ha_df = None if ha_err else ha_res

    if ha_df is None or ha_df.empty:
        return main_df, warning

    combined = pd.concat([main_df, ha_df])
    combined["last_hit_date"] = pd.to_datetime(combined["last_hit_date"], errors="coerce")
    subset = ["vsys", "rule_name"] if "vsys" in combined.columns else ["rule_name"]
    combined = combined.sort_values("last_hit_date", ascending=False, na_position="last")
    return combined.drop_duplicates(subset=subset, keep="first"), warning


async def _collect_live_export(
    device: models.Device,
    export_type: str,
    use_ssh: bool,
    loop: asyncio.AbstractEventLoop,
    timeout: int,
    ssh_command_mode: str | None = None,
) -> tuple[Any, str | None]:
    """(데이터, 경고) 반환. 경고는 일부만 수집된 경우(hit_dates의 주 장비/HA 한쪽 실패)에만 채워진다."""
    if export_type == "hit_dates":
        return await _collect_hit_dates(device, use_ssh, loop, timeout, ssh_command_mode)

    try:
        collector = create_collector_from_device(device)
    except Exception as e:
        raise RuntimeError(f"Collector 초기화 실패 ({device.name}): {e}") from e

    try:
        await asyncio.wait_for(loop.run_in_executor(IO_EXECUTOR, collector.connect), timeout=min(timeout, 60))
    except asyncio.TimeoutError as e:
        raise RuntimeError(f"장비 연결 타임아웃 ({device.name})") from e
    except Exception as e:
        raise RuntimeError(f"장비 연결 실패 ({device.name}): {e}") from e

    try:
        if export_type == "policies":
            df = await asyncio.wait_for(
                loop.run_in_executor(IO_EXECUTOR, collector.export_security_rules), timeout=timeout
            )
            return _normalize_policy_df(df), None
        elif export_type == "objects":
            net_obj = await loop.run_in_executor(IO_EXECUTOR, collector.export_network_objects)
            net_grp = await loop.run_in_executor(IO_EXECUTOR, collector.export_network_group_objects)
            svc_obj = await loop.run_in_executor(IO_EXECUTOR, collector.export_service_objects)
            svc_grp = await loop.run_in_executor(IO_EXECUTOR, collector.export_service_group_objects)
            return _normalize_object_dfs(net_obj, net_grp, svc_obj, svc_grp), None
        raise ValueError(f"지원하지 않는 추출 종류: {export_type}")
    finally:
        try:
            await loop.run_in_executor(IO_EXECUTOR, collector.disconnect)
        except Exception:
            pass


async def _update_export_task(
    task_id: int,
    *,
    status: str | None = None,
    step: str | None = None,
    progress_current: int | None = None,
    progress_total: int | None = None,
    error_message: str | None = None,
    result_file_path: str | None = None,
    result_filename: str | None = None,
) -> None:
    """ExportTask 상태를 갱신하고 WebSocket으로 브로드캐스트한다."""
    async with SessionLocal() as db:
        task = await db.get(models.ExportTask, task_id)
        if not task:
            return
        if status is not None:
            task.status = status
            if status == "in_progress" and task.started_at is None:
                task.started_at = _now_kst()
            if status in ("success", "failure"):
                task.completed_at = _now_kst()
        if step is not None:
            task.step = step
        if progress_current is not None:
            task.progress_current = progress_current
        if progress_total is not None:
            task.progress_total = progress_total
        if error_message is not None:
            task.error_message = error_message
        if result_file_path is not None:
            task.result_file_path = result_file_path
        if result_filename is not None:
            task.result_filename = result_filename

        db.add(task)
        await db.commit()
        await db.refresh(task)

        await websocket_manager.broadcast_export_status(
            task_id=task.id,
            status=task.status,
            step=task.step,
            progress_current=task.progress_current,
            progress_total=task.progress_total,
            error=task.error_message,
            result_filename=task.result_filename,
        )


async def run_export_task(task_id: int) -> None:
    """
    ExportTask 1건을 처리하는 오케스트레이터.

    1. 대상 장비 목록 로드
    2. 장비별 데이터 수집 (source='live'면 실시간 접속, 'db'면 동기화된 데이터 사용)
    3. 엑셀 생성 및 디스크 저장 (병합 옵션 처리)
    4. 최종 상태 반영 (성공/실패)
    """
    async with SessionLocal() as db:
        task = await db.get(models.ExportTask, task_id)
        if not task:
            logger.error(f"[export] ExportTask {task_id}를 찾을 수 없습니다.")
            return
        device_ids: list[int] = task.device_ids
        export_type: str = task.export_type
        source: str = task.source
        merge: bool = task.merge
        use_ssh: bool = task.use_ssh
        timeout: int = task.timeout_seconds
        ssh_command_mode: str | None = task.ssh_command_mode

        devices = []
        for device_id in device_ids:
            device = await crud.device.get_device(db, device_id=device_id)
            if device:
                devices.append(device)

    if not devices:
        await _update_export_task(task_id, status="failure", error_message="대상 장비를 찾을 수 없습니다.")
        return

    await _update_export_task(
        task_id, status="in_progress", step="시작 중...", progress_current=0, progress_total=len(devices)
    )

    loop = asyncio.get_running_loop()
    per_device_data: dict[int, Any] = {}
    warnings: list[tuple[str, str]] = []
    last_error: Exception | None = None
    label = EXPORT_TYPE_LABEL[export_type]

    try:
        for idx, device in enumerate(devices, start=1):
            if await _is_cancelled(task_id):
                logger.info(f"[export] 작업 취소됨 task_id={task_id}")
                return
            await _update_export_task(task_id, step=f"{device.name} 처리 중 ({idx}/{len(devices)})")
            try:
                if source == "db":
                    async with SessionLocal() as db:
                        if export_type == "policies":
                            per_device_data[device.id] = _normalize_policy_df(await _collect_db_policies(db, device.id))
                        elif export_type == "objects":
                            per_device_data[device.id] = await _collect_db_objects(db, device.id)
                        else:
                            per_device_data[device.id] = _normalize_hit_dates_df(await _collect_db_hit_dates(db, device.id))
                else:
                    data, warning = await _collect_live_export(device, export_type, use_ssh, loop, timeout, ssh_command_mode)
                    if export_type == "hit_dates":
                        async with SessionLocal() as db:
                            data = await _enrich_hit_dates_with_seq(db, device.id, data)
                        data = _normalize_hit_dates_df(data)
                    per_device_data[device.id] = data
                    if warning:
                        warnings.append((device.name, warning))
            except Exception as e:
                # 한 장비의 실패가 다른 장비의 수집 결과까지 버리지 않도록 기록만 하고 계속 진행
                logger.error(f"[export] 장비 수집 실패 task_id={task_id} device={device.name}: {e}", exc_info=True)
                last_error = e
                warnings.append((device.name, f"수집 실패({_err_text(e)}) — 결과에서 제외"))
            await _update_export_task(task_id, progress_current=idx)

        if await _is_cancelled(task_id):
            logger.info(f"[export] 작업 취소됨 task_id={task_id}")
            return

        collected = [d for d in devices if d.id in per_device_data]
        if not collected:
            raise last_error if last_error else RuntimeError("수집된 데이터가 없습니다.")

        await _update_export_task(task_id, step="엑셀 생성 중...")
        today = date.today().strftime("%Y-%m-%d")

        warning_sheet = (
            {WARNING_SHEET_NAME: pd.DataFrame(warnings, columns=["장비", "내용"])} if warnings else {}
        )
        if merge and len(devices) > 1:
            merged_sheets: dict[str, pd.DataFrame] = {}
            for device in collected:
                data = per_device_data[device.id]
                if isinstance(data, dict):
                    for sheet_name, df in data.items():
                        merged_sheets[f"{sheet_name}_{device.name}"[:31]] = df
                else:
                    merged_sheets[device.name[:31]] = data
            output = _multi_sheet_excel({**merged_sheets, **warning_sheet})
            filename = f"{today}_통합_{label}.xlsx"
        else:
            device = collected[0]
            data = per_device_data[device.id]
            if isinstance(data, dict):
                output = _multi_sheet_excel({**data, **warning_sheet})
            elif warning_sheet:
                output = _multi_sheet_excel({label: data, **warning_sheet})
            else:
                output = _single_sheet_excel(data, label)
            filename = f"{today}_{device.name}_{label}.xlsx"

        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        file_path = EXPORT_DIR / f"{task_id}.xlsx"
        output.seek(0)
        file_path.write_bytes(output.read())

        await _update_export_task(
            task_id,
            status="success",
            step="완료",
            progress_current=len(devices),
            result_file_path=str(file_path),
            result_filename=filename,
            # 일부만 수집된 경우: 성공 상태로 완료하되 경고 내용을 error_message에 담아 화면에 표시한다
            error_message=" / ".join(f"{name}: {msg}" for name, msg in warnings) if warnings else None,
        )
    except asyncio.TimeoutError:
        await _update_export_task(task_id, status="failure", error_message=f"데이터 수집 타임아웃 ({timeout}초 초과)")
    except NotImplementedError:
        await _update_export_task(task_id, status="failure", error_message="이 장비는 해당 기능을 지원하지 않습니다.")
    except Exception as e:
        logger.error(f"[export] 작업 실패 task_id={task_id}: {e}", exc_info=True)
        await _update_export_task(task_id, status="failure", error_message=str(e))
