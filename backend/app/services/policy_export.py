"""정책 검색 결과를 서버에서 바로 엑셀로 만든다.

장비 여러 대를 조건 없이 조회하면 결과가 수만~수십만 건이라 화면(그리드)에 띄우거나 브라우저에서
엑셀을 만들면 멈춘다. 이 경로는 검색 결과를 브라우저로 보내지 않고 xlsx 파일만 내려준다.
열 구성은 정책 화면의 'Excel로 내보내기'(PoliciesPage.handleExport)와 같게 유지한다.
"""
import asyncio
from io import BytesIO
from typing import Dict, List

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud, schemas
from app.core.executors import CPU_EXECUTOR
from app.core.excel_safe import excel_safe_df
from app.models.device import Device

POLICY_EXPORT_COLUMNS = [
    "장비명", "#", "정책명", "액션", "활성", "출발지", "목적지", "서비스",
    "사용자", "보안 프로파일", "카테고리", "설명", "마지막 사용일",
]
_WIDTHS = {"장비명": 18, "#": 7, "정책명": 30, "액션": 9, "활성": 8, "출발지": 40, "목적지": 40, "서비스": 30,
           "사용자": 20, "보안 프로파일": 20, "카테고리": 20, "설명": 40, "마지막 사용일": 20}


def policy_export_rows(policies, device_names: Dict[int, str]) -> List[dict]:
    return [{
        "장비명": device_names.get(p.device_id, str(p.device_id)),
        "#": p.seq,
        "정책명": p.rule_name,
        "액션": p.action,
        "활성": "활성" if p.enable else "비활성",
        "출발지": p.source,
        "목적지": p.destination,
        "서비스": p.service,
        "사용자": p.user or "",
        "보안 프로파일": p.security_profile,
        "카테고리": p.category,
        "설명": p.description,
        "마지막 사용일": p.last_hit_date.strftime("%Y-%m-%d %H:%M:%S") if p.last_hit_date else None,
    } for p in policies]


def _rows_to_xlsx(rows: List[dict]) -> bytes:
    """동기 — 수십만 행이면 수십 초 걸리므로 CPU_EXECUTOR에서 호출한다."""
    buf = BytesIO()
    df = excel_safe_df(pd.DataFrame(rows, columns=POLICY_EXPORT_COLUMNS))
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="방화벽정책")
        ws = writer.sheets["방화벽정책"]
        for i, cell in enumerate(ws[1]):
            cell.fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
            cell.font = Font(bold=True, color="FFFFFF", size=11)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.column_dimensions[cell.column_letter].width = _WIDTHS[POLICY_EXPORT_COLUMNS[i]]
        ws.freeze_panes = "A2"
    return buf.getvalue()


async def build_policy_export(db: AsyncSession, req: schemas.PolicySearchRequest) -> bytes:
    policies = await crud.policy.search_policies(db=db, req=req)
    names = dict((await db.execute(select(Device.id, Device.name).where(Device.id.in_(req.device_ids)))).all())
    rows = policy_export_rows(policies, names)
    return await asyncio.get_running_loop().run_in_executor(CPU_EXECUTOR, _rows_to_xlsx, rows)
