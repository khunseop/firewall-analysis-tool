"""정기 점검 보고서.

장비마다 분석 종류별 '마지막 성공 결과'를 모아 엑셀 하나로 만든다. 분석을 다시 돌리지 않으므로
보고서를 만들기 전에 필요한 분석을 먼저 실행해 둔다(요약 시트에 실행일이 함께 나온다).
시트: 요약(장비 × 분석 건수·실행일), 분석별 상세, 안내.
"""
import asyncio
from io import BytesIO
from typing import Dict, List

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.excel_safe import excel_safe_df
from app.core.executors import CPU_EXECUTOR
from app.models.analysis import AnalysisResult, AnalysisTask, AnalysisTaskStatus, AnalysisTaskType
from app.models.device import Device


def _pol(r: dict) -> dict:
    p = r.get("policy") or {}
    return {
        "순번": p.get("seq"), "정책명": p.get("rule_name"), "액션": p.get("action"),
        "활성": "활성" if p.get("enable") else "비활성",
        "출발지": p.get("source"), "목적지": p.get("destination"), "서비스": p.get("service"),
        "설명": p.get("description"),
    }


def _risky(r: dict) -> str:
    ports = r.get("removed_risky_ports")
    if isinstance(ports, list) and ports:
        return ", ".join(str(x) for x in ports)
    return str(r.get("risky_port_def") or "")


# (분석 종류, 보고서 이름, 결과 행 → 상세 행(None이면 제외), 건수를 세트 번호로 셀지)
_TYPES: List[tuple] = [
    (AnalysisTaskType.OVER_PERMISSIVE, "과허용 정책",
     lambda r: {"판정": ", ".join(r["risk_flags"]), **_pol(r)} if r.get("risk_flags") else None, False),
    (AnalysisTaskType.UNUSED, "미사용 정책",
     lambda r: {"사유": r.get("reason"), "미사용 일수": r.get("days_unused"), **_pol(r)}, False),
    (AnalysisTaskType.RISKY_PORTS, "위험 포트",
     lambda r: {"위험 포트": _risky(r), **_pol(r)}, False),
    (AnalysisTaskType.POLICY_EXPIRY, "만료 정책",
     lambda r: {"상태": r.get("status"), "만료일": r.get("end_date"), **_pol(r)}, False),
    (AnalysisTaskType.REDUNDANCY, "중복 정책",
     lambda r: {"중복번호": r.get("set_number"),
                "구분": {"UPPER": "상위", "LOWER": "하위"}.get(r.get("type"), r.get("type")), **_pol(r)}, True),
    (AnalysisTaskType.UNREFERENCED_OBJECTS, "미참조 객체",
     lambda r: {"객체명": r.get("object_name"), "객체 유형": r.get("object_type")}, False),
    (AnalysisTaskType.DUPLICATE_OBJECTS, "중복 객체",
     lambda r: {"묶음": r.get("set_number"), "종류": r.get("kind"), "객체명": r.get("name"),
                "값": r.get("value"), "정책에서 직접 사용": r.get("policy_refs")}, True),
]
_SET_KEY = {"중복 정책": "중복번호", "중복 객체": "묶음"}


async def collect_report(db: AsyncSession, device_ids: List[int]) -> dict:
    names = dict((await db.execute(
        select(Device.id, Device.name).where(Device.id.in_(device_ids)))).all())
    types = [t for t, *_ in _TYPES]
    tasks = (await db.execute(
        select(AnalysisTask).where(
            AnalysisTask.device_id.in_(device_ids),
            AnalysisTask.task_type.in_(types),
            AnalysisTask.task_status == AnalysisTaskStatus.SUCCESS,
        ).order_by(AnalysisTask.completed_at.desc(), AnalysisTask.id.desc())
    )).scalars().all()
    latest: Dict[tuple, AnalysisTask] = {}
    for t in tasks:
        latest.setdefault((t.device_id, t.task_type), t)

    results = {}
    if latest:
        ids = [t.id for t in latest.values()]
        for i in range(0, len(ids), 800):
            for res in (await db.execute(
                select(AnalysisResult).where(AnalysisResult.task_id.in_(ids[i:i + 800]))
            )).scalars().all():
                results[res.task_id] = res.result_data

    ordered = sorted(device_ids, key=lambda d: names.get(d, str(d)))
    summary, sheets = [], {label: [] for _, label, _, _ in _TYPES}
    for dev in ordered:
        dev_name = names.get(dev, str(dev))
        row = {"장비": dev_name}
        for ttype, label, extract, by_set in _TYPES:
            task = latest.get((dev, ttype))
            if task is None:
                row[label], row[f"{label} 실행일"] = None, "미실행"
                continue
            data = results.get(task.id) or []
            details = [d for d in (extract(r) for r in data if isinstance(r, dict)) if d is not None]
            sheets[label].extend({"장비": dev_name, **d} for d in details)
            row[label] = len({d[_SET_KEY[label]] for d in details}) if by_set else len(details)
            when = task.completed_at or task.created_at
            row[f"{label} 실행일"] = when.strftime("%Y-%m-%d") if when else ""
        summary.append(row)
    return {"summary": summary, "sheets": sheets}


_GUIDE = [
    "이 보고서는 장비마다 각 분석의 '마지막으로 성공한 결과'를 모은 것입니다. 보고서를 만들 때 분석을 다시 실행하지 않습니다.",
    "요약 시트의 '실행일'이 오래됐다면 FAT의 분석 화면에서 그 분석을 다시 실행한 뒤 보고서를 다시 받으세요.",
    "'미실행'은 그 장비에서 그 분석을 성공적으로 돌린 적이 없다는 뜻입니다. 0은 분석했고 해당 항목이 없었다는 뜻입니다.",
    "과허용 정책은 판정 기준을 넘은 '검토 대상'만 셉니다. 중복 정책·중복 객체는 묶음(세트) 수를 셉니다.",
]


def _style(ws, widths: Dict[str, int]):
    for cell in ws[1]:
        cell.fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        cell.font = Font(bold=True, color="FFFFFF", size=11)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[cell.column_letter].width = widths.get(str(cell.value), 14)
    ws.freeze_panes = "B2"


_WIDTHS = {"장비": 20, "정책명": 28, "출발지": 36, "목적지": 36, "서비스": 26, "설명": 36, "판정": 30,
           "객체명": 28, "값": 30, "위험 포트": 24, "사유": 16}


def _to_xlsx(report: dict) -> bytes:
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        excel_safe_df(pd.DataFrame(report["summary"])).to_excel(writer, index=False, sheet_name="요약")
        _style(writer.sheets["요약"], _WIDTHS)
        for label, rows in report["sheets"].items():
            if not rows:
                continue
            excel_safe_df(pd.DataFrame(rows)).to_excel(writer, index=False, sheet_name=label)
            _style(writer.sheets[label], _WIDTHS)
        pd.DataFrame({"안내": _GUIDE}).to_excel(writer, index=False, sheet_name="안내")
        writer.sheets["안내"].column_dimensions["A"].width = 120
    return buf.getvalue()


async def build_check_report(db: AsyncSession, device_ids: List[int]) -> bytes:
    report = await collect_report(db, device_ids)
    return await asyncio.get_running_loop().run_in_executor(CPU_EXECUTOR, _to_xlsx, report)

