"""시스템 현황 엑셀(A~AP, 42열)을 복사해 붙여넣은 텍스트로 미리보기를 만든다 (대시보드 서버 없이)."""
import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.models.device import Device
from app.services.system_import.paste import COLUMN_LABELS, PasteParseError, parse_pasted_text
from app.services.system_import.service import build_preview_from_paste

HEADER = "\t".join(COLUMN_LABELS)


def _row(**values):
    keys = ["status", "category", "classification", "product_group", "target", "hostname", "task_name", "vendor",
            "model", "ip", "serial", "itrm_no", "intro_date", "link_schedule", "os_install_date", "os_name"]
    cells = [""] * 42
    for k, v in values.items():
        cells[keys.index(k)] = v
    return "\t".join(cells)


def test_parse_with_header_maps_columns_by_position():
    text = "\n".join([HEADER, _row(hostname="fwap", ip="10.0.0.1", vendor="Paloalto", model="PA-3220",
                                   serial="0123", os_install_date="2023.01.05", status="운영"), ""])
    rows, warnings = parse_pasted_text(text)
    assert warnings == []
    r = rows[0]
    assert (r.hostname, r.ip, r.vendor, r.model, r.serial, r.os_install_date, r.status) == (
        "fwap", "10.0.0.1", "Paloalto", "PA-3220", "0123", "2023.01.05", "운영")


def test_header_found_below_title_rows_and_blank_rows_skipped():
    text = "\n".join(["현황 파일", "", HEADER, _row(hostname="a", ip="10.0.0.1"), "\t" * 41, _row(hostname="b", ip="10.0.0.2")])
    rows, _ = parse_pasted_text(text)
    assert [r.hostname for r in rows] == ["a", "b"]


def test_without_header_reads_by_position_and_warns():
    rows, warnings = parse_pasted_text(_row(hostname="a", ip="10.0.0.1"))
    assert rows[0].hostname == "a" and any("머리글" in w for w in warnings)


def test_wrong_column_count_warns():
    text = "\n".join([HEADER, "\t".join(["운영", "", "", "", "", "a", "", "", "", "10.0.0.1"])])
    _, warnings = parse_pasted_text(text)
    assert any("열 수" in w for w in warnings)


def test_quoted_cell_with_newline_stays_one_cell():
    text = "\n".join([HEADER, _row(hostname="a", ip="10.0.0.1", task_name='"본사\nFW"')])
    rows, _ = parse_pasted_text(text)
    assert len(rows) == 1 and rows[0].task_name == "본사\nFW"


def test_empty_paste_is_an_error():
    with pytest.raises(PasteParseError):
        parse_pasted_text(HEADER + "\n\n")


def test_preview_from_paste_matches_devices():
    text = "\n".join([HEADER, _row(hostname="fwap", ip="10.0.0.1", vendor="Paloalto", model="PA-3220", status="운영")])

    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        async with maker() as db:
            db.add(Device(name="FW-A", ip_address="10.0.0.1", vendor="paloalto", username="u", password="p"))
            await db.commit()
            preview = await build_preview_from_paste(db, text)
        await engine.dispose()
        return preview

    preview = asyncio.run(scenario())
    assert [d.device_name for d in preview.diffs] == ["FW-A"]
    assert {c.field: c.new for c in preview.diffs[0].changes}["model"] == "PA-3220"


def test_endpoint_rejects_unreadable_paste_with_400():
    from fastapi import HTTPException
    from app.api.api_v1.endpoints.system_import import preview_system_import
    from app.schemas.system_import import PreviewRequest

    with pytest.raises(HTTPException) as e:
        asyncio.run(preview_system_import(PreviewRequest(pasted_text=HEADER), db=None))
    assert e.value.status_code == 400
