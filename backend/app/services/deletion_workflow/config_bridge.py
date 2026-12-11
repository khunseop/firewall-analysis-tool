"""삭제 워크플로우 설정(Settings) 연동 로직 — Task 15 예외 누적 저장."""
import datetime
import io
import logging
from typing import List, Optional, Tuple

import pandas as pd
from sqlalchemy.ext.asyncio import AsyncSession

# 설정 입출력은 config_store가 전담한다 — 기존 import 경로(load_config_dict 등)를 유지하기 위해 다시 내보낸다.
from app.services.deletion_workflow.config_store import (  # noqa: F401
    SETTINGS_KEY,
    DeletionWorkflowConfigError,
    load_config_dict,
    update_section,
)

logger = logging.getLogger(__name__)

async def save_task15_exceptions_to_settings(
    db: AsyncSession,
    device_id: int,
    output_files: List[Tuple[str, bytes]],
    reference_date: Optional[datetime.date],
    unused_threshold_days: int,
) -> None:
    """
    Task 15 출력 파일(중복정리 결과 Excel의 '중복정책정리' 시트)에서
    '미사용예외' 컬럼이 True인 대상을 추출해 Settings의 duplicate_policies에 누적 저장.
    ('예외' 시트=전체만료/차단영향위험 대상은 해당 프로젝트 내 중복정리 용도로만 쓰이므로 제외)
    (device_id, name) 기준 중복 시 expires_at이 더 긴 항목으로 교체.
    """
    df_exc: Optional[pd.DataFrame] = None
    for fname, data in output_files:
        if not fname.endswith('.xlsx'):
            continue
        try:
            sheets = pd.read_excel(io.BytesIO(data), sheet_name=None)
        except Exception:
            continue
        target_sheet = sheets.get('중복정책정리')
        if target_sheet is None:
            continue
        df_exc = target_sheet
        break

    if df_exc is None or df_exc.empty or 'Rule Name' not in df_exc.columns or '미사용예외' not in df_exc.columns:
        return

    df_exc = df_exc[df_exc['미사용예외'] == True]  # noqa: E712
    if df_exc.empty:
        return

    today = reference_date or datetime.date.today()
    expires_at = today + datetime.timedelta(days=unused_threshold_days)

    new_entries: List[dict] = []
    for _, row in df_exc.drop_duplicates(subset=['Rule Name']).iterrows():
        name = row.get('Rule Name')
        if not name:
            continue
        new_entries.append({
            "device_id": device_id,
            "name": str(name),
            "reason": "중복정책_미사용예외",
            "registered_at": today.strftime('%Y-%m-%d'),
            "expires_at": expires_at.strftime('%Y-%m-%d'),
        })

    if not new_entries:
        return

    cfg = await load_config_dict(db)  # 손상된 설정이면 덮어쓰지 않고 예외로 멈춘다
    existing: List[dict] = cfg.get("exceptions", {}).get("duplicate_policies", [])

    # (device_id, name) 키로 인덱싱, expires_at이 더 긴 것으로 교체
    merged: dict = {(e["device_id"], e["name"]): e for e in existing}
    for entry in new_entries:
        key = (entry["device_id"], entry["name"])
        if key in merged:
            try:
                existing_exp = merged[key].get("expires_at", "")
                new_exp = entry.get("expires_at", "")
                if new_exp > existing_exp:
                    merged[key] = entry
            except Exception:
                merged[key] = entry
        else:
            merged[key] = entry

    await update_section(db, ["exceptions", "duplicate_policies"], list(merged.values()), "Task 15 자동 반영")

    logger.info(f"Task 15 예외 {len(new_entries)}건 → Settings duplicate_policies 저장 완료")
