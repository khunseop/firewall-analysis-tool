import datetime
import json
import logging
from io import BytesIO
from typing import Any, Dict, List
from urllib.parse import quote

import openpyxl
import yaml
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud, schemas
from app.core.auth import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.services.deletion_workflow import config_store

logger = logging.getLogger(__name__)
router = APIRouter()

# ──────────────────────────────────────────────
# 일반 설정 엔드포인트
# ──────────────────────────────────────────────

@router.get("/", response_model=List[schemas.Settings])
async def read_settings(db: AsyncSession = Depends(get_db)):
    """모든 설정 조회"""
    return await crud.settings.get_all_settings(db)


@router.get("/{key}", response_model=schemas.Settings)
async def read_setting(key: str, db: AsyncSession = Depends(get_db)):
    """특정 설정 조회"""
    setting = await crud.settings.get_setting(db, key=key)
    if setting is None:
        raise HTTPException(status_code=404, detail="Setting not found")
    return setting


@router.put("/{key}", response_model=schemas.Settings)
async def update_setting(
    key: str,
    setting_in: schemas.SettingsUpdate,
    db: AsyncSession = Depends(get_db),
):
    """설정 업데이트 (없으면 생성)"""
    from app.services.change_summary import ENABLED_KEY, TIME_KEY, validate_change_summary_setting

    from app.services.ip_access import ENABLED_KEY as IP_ACL_KEY

    if key == IP_ACL_KEY:
        # 접속 IP 제한은 잠김 방지 검사와 관리자 확인이 있는 /access-control에서만 바꾼다
        raise HTTPException(status_code=403, detail="접속 IP 제한은 설정 > 접속 제한 탭(관리자)에서만 바꿀 수 있습니다.")
    error = validate_change_summary_setting(key, setting_in.value or "")
    if error:
        raise HTTPException(status_code=422, detail=error)
    setting = await crud.settings.get_setting(db, key=key)
    if setting is None:
        setting_create = schemas.SettingsCreate(
            key=key,
            value=setting_in.value,
            description=setting_in.description,
        )
        created_setting = await crud.settings.create_setting(db, setting_create)
        if key == "sync_parallel_limit":
            from app.services.sync.tasks import reset_sync_semaphore
            await reset_sync_semaphore()
        if key in (ENABLED_KEY, TIME_KEY):
            await _apply_change_summary()
        return created_setting

    updated_setting = await crud.settings.update_setting(
        db=db, db_obj=setting, obj_in=setting_in
    )
    if key == "sync_parallel_limit":
        from app.services.sync.tasks import reset_sync_semaphore
        await reset_sync_semaphore()
    if key in (ENABLED_KEY, TIME_KEY):
        await _apply_change_summary()
    return updated_setting


async def _apply_change_summary():
    """변경 요약 알림 설정을 저장하면 재시작 없이 바로 스케줄에 반영한다."""
    from app.services.scheduler import sync_scheduler
    await sync_scheduler.apply_change_summary()


# ──────────────────────────────────────────────
# 정책 삭제 워크플로우 설정 엔드포인트
# ──────────────────────────────────────────────

class DeletionWorkflowConfigPayload(BaseModel):
    config: Dict[str, Any]


class ParsingTestRequest(BaseModel):
    request_parsing: Dict[str, Any]
    rule_name: str = ""
    description: str = ""


def _validation_error(errors: List[Dict[str, str]]) -> HTTPException:
    return HTTPException(status_code=422, detail={"message": f"고쳐야 할 설정 {len(errors)}건", "errors": errors})


@router.get("/deletion-workflow/config")
async def get_deletion_workflow_config(db: AsyncSession = Depends(get_db)):
    """삭제 워크플로우 설정 조회. status: ok / missing(기본값) / corrupt(저장값 손상 — 실행이 멈춤)."""
    result = await config_store.load_config(db)
    return {**result, "warnings": config_store.config_warnings(result["config"])}


@router.put("/deletion-workflow/config")
async def update_deletion_workflow_config(
    payload: DeletionWorkflowConfigPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """검증 후 저장하고 변경 이력에 남긴다. 오류가 있으면 422 {errors:[{path, message}]}."""
    try:
        return await config_store.save_config(db, payload.config, current_user.username)
    except config_store.ConfigValidationError as e:
        raise _validation_error(e.errors)


@router.get("/deletion-workflow/config/history")
async def list_deletion_workflow_config_history(db: AsyncSession = Depends(get_db)):
    return await config_store.list_history(db)


@router.get("/deletion-workflow/config/history/{version}")
async def get_deletion_workflow_config_version(version: int, db: AsyncSession = Depends(get_db)):
    try:
        return await config_store.get_version(db, version)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"설정 버전 {version}을(를) 찾을 수 없습니다.")


@router.post("/deletion-workflow/config/history/{version}/restore")
async def restore_deletion_workflow_config_version(
    version: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return await config_store.restore_version(db, version, current_user.username)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"설정 버전 {version}을(를) 찾을 수 없습니다.")
    except config_store.ConfigValidationError as e:
        raise _validation_error(e.errors)


@router.post("/deletion-workflow/test-parsing")
async def test_deletion_workflow_parsing(req: ParsingTestRequest):
    """저장하지 않은 신청 정보 인식 정규식으로 샘플 정책을 실제 파서에 돌려 본다."""
    from app.services.deletion_workflow.core.config_manager import ConfigManager
    from app.services.deletion_workflow.processors.request_parser import RequestParser

    cfg = config_store.default_config()
    cfg["policy_processing"]["request_parsing"].update(req.request_parsing)
    errors = [e for e in config_store.validate_config(cfg) if e["path"].startswith("policy_processing.request_parsing.")]
    if errors:
        return {"result": None, "errors": errors}
    result = RequestParser(ConfigManager(config_dict=cfg)).parse_request_info(req.rule_name, req.description)
    return {"result": jsonable_encoder(result), "errors": []}


@router.post("/deletion-workflow/parse-yaml")
async def parse_yaml_to_json(request: Request):
    """YAML 텍스트를 JSON으로 파싱하여 반환합니다 (중복정책 예외 표에 Task 15 산출 YAML을 붙여 넣을 때 사용)."""
    raw = await request.body()
    try:
        result = yaml.safe_load(raw.decode("utf-8"))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"YAML 파싱 오류: {e}")
    return {"data": result}


@router.get("/deletion-workflow/config/export")
async def export_deletion_workflow_config(db: AsyncSession = Depends(get_db)):
    """현재 삭제 워크플로우 설정을 JSON 파일로 다운로드합니다. 손상된 설정은 내보낼 수 없습니다."""
    result = await config_store.load_config(db)
    if result["status"] == "corrupt":
        raise HTTPException(status_code=409, detail="저장된 설정이 손상되어 내보낼 수 없습니다. 먼저 변경 이력에서 되돌리세요.")

    today = datetime.date.today().strftime("%Y%m%d")
    filename = f"deletion_workflow_config_{today}.json"
    content = json.dumps({"version": 1, "exported_at": today, "config": result["config"]},
                         ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename, safe='')}"},
    )


@router.post("/deletion-workflow/config/import")
async def import_deletion_workflow_config(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JSON 백업 파일에서 삭제 워크플로우 설정을 복구합니다(검증·변경 이력 경유)."""
    raw = await file.read()
    try:
        data = json.loads(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="유효하지 않은 JSON 파일입니다.")

    # {"version":1, "config":{...}} 형식 또는 config 직접 포함 둘 다 허용
    config = data.get("config", data) if isinstance(data, dict) else None
    if not isinstance(config, dict):
        raise HTTPException(status_code=400, detail="설정 형식이 올바르지 않습니다.")

    try:
        saved = await config_store.save_config(db, config, f"{current_user.username} (백업 복구)")
    except config_store.ConfigValidationError as e:
        raise _validation_error(e.errors)
    return {"ok": True, "message": "설정이 복구되었습니다.", "version": saved["version"]}


# ──────────────────────────────────────────────
# 예외 설정 — 엑셀 일괄등록
# ──────────────────────────────────────────────

_EXCEPTION_CATEGORY_META = {
    "request_ids": {"key_field": "id", "key_label": "신청번호"},
    "static_list": {"key_field": "name", "key_label": "정책명"},
}


@router.get("/deletion-workflow/exceptions/{category}/excel-template")
async def download_exception_excel_template(category: str):
    """예외 설정(신청번호/정책명) 일괄등록용 엑셀 서식 파일 다운로드"""
    meta = _EXCEPTION_CATEGORY_META.get(category)
    if meta is None:
        raise HTTPException(status_code=404, detail="지원하지 않는 예외 카테고리입니다.")

    key_label = meta["key_label"]
    headers = [f"{key_label}*", "사유", "시작일 (YYYY-MM-DD)", "만료일 (YYYY-MM-DD)"]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "예외 등록"

    header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_alignment = Alignment(horizontal="center", vertical="center")

    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment

    example_key = "REQ-1234" if category == "request_ids" else "allow_xxx"
    example_data = [
        [example_key, "임시예외", "", ""],
    ]
    example_fill = PatternFill(start_color="E7E6E6", end_color="E7E6E6", fill_type="solid")
    example_font = Font(size=10)
    for row_idx, row_data in enumerate(example_data, start=2):
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.fill = example_fill
            cell.font = example_font

    ws2 = wb.create_sheet("설명")
    instructions = [
        ["필드명", "설명", "필수 여부", "예시"],
        [key_label, f"{key_label} 값", "필수", example_key],
        ["사유", "예외 등록 사유", "선택", "임시예외"],
        ["시작일", "예외 적용 시작일 (비우면 즉시 적용)", "선택", "2026-01-01"],
        ["만료일", "예외 적용 만료일 (비우면 무기한)", "선택", "2026-12-31"],
        ["", "", "", ""],
        ["주의사항", "", "", ""],
        ["- * 표시된 필드는 필수 입력 항목입니다.", "", "", ""],
        ["- 예시 행은 삭제하고 실제 데이터를 입력하세요.", "", "", ""],
    ]
    for row_idx, row_data in enumerate(instructions, start=1):
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws2.cell(row=row_idx, column=col_idx, value=value)
            if row_idx == 1:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = header_alignment

    column_widths = [20, 30, 22, 22]
    for col_idx, width in enumerate(column_widths, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws2.column_dimensions['A'].width = 25
    ws2.column_dimensions['B'].width = 40
    ws2.column_dimensions['C'].width = 12
    ws2.column_dimensions['D'].width = 20

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"{category}_template.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/deletion-workflow/exceptions/{category}/excel-import")
async def import_exception_excel(category: str, file: UploadFile = File(...)):
    """엑셀 파일을 파싱해 예외 항목 리스트를 반환합니다 (DB에는 저장하지 않음 — 프론트에서 병합 후 별도 저장)."""
    meta = _EXCEPTION_CATEGORY_META.get(category)
    if meta is None:
        raise HTTPException(status_code=404, detail="지원하지 않는 예외 카테고리입니다.")
    if not file.filename or not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(status_code=400, detail="엑셀 파일(.xlsx, .xls)만 업로드 가능합니다.")

    key_field = meta["key_field"]
    key_label = meta["key_label"]
    key_header = f"{key_label}*"

    try:
        contents = await file.read()
        wb = openpyxl.load_workbook(BytesIO(contents))
        ws = wb.active

        header_row = [cell.value for cell in ws[1]]
        header_mapping = {
            key_header: key_field,
            "사유": "reason",
            "시작일 (YYYY-MM-DD)": "start",
            "만료일 (YYYY-MM-DD)": "until",
        }

        if key_header not in header_row:
            raise HTTPException(status_code=400, detail=f"필수 컬럼이 없습니다: {key_header}")

        items = []
        errors = []
        for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            if not any(row):
                continue

            item = {}
            missing_key = False
            for col_idx, header in enumerate(header_row):
                if header not in header_mapping:
                    continue
                field_name = header_mapping[header]
                value = row[col_idx]

                if isinstance(value, str):
                    value = value.strip()
                    if not value:
                        value = None
                elif value is not None and hasattr(value, "strftime"):
                    value = value.strftime("%Y-%m-%d")
                elif field_name == key_field and isinstance(value, (int, float)):
                    # 신청번호/정책명을 숫자로만 입력한 경우 openpyxl이 int/float로 읽어오므로
                    # is_excepted()의 문자열 포함 비교(`id in value`)가 깨지지 않도록 문자열로 정규화
                    value = str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)

                if header == key_header and not value:
                    errors.append(f"{row_idx}행: {key_header} 필드는 필수입니다.")
                    missing_key = True
                    break

                if value is not None:
                    item[field_name] = value

            if missing_key:
                continue
            if key_field not in item:
                continue
            item.setdefault("reason", "")
            items.append(item)

        if errors:
            raise HTTPException(status_code=400, detail="\n".join(errors))
        if not items:
            raise HTTPException(status_code=400, detail="등록할 예외 데이터가 없습니다.")

        return items
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"예외 엑셀 파싱 실패: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"엑셀 파싱 실패: {str(e)}")
