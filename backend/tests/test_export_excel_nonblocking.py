"""엑셀 내보내기가 이벤트 루프를 막지 않아야 한다 — 막으면 내보내는 동안 FAT 서버 전체가 응답하지 않는다
(과허용 분석 결과처럼 큰 결과를 내보낼 때 다른 화면·동기화가 멈추던 문제)."""
import asyncio
import time
from io import BytesIO

from app.api.api_v1.endpoints import export


def test_export_does_not_block_event_loop(monkeypatch):
    def slow_build(data):
        time.sleep(0.5)  # 큰 엑셀을 만드는 CPU 작업 흉내
        return BytesIO(b"x")
    monkeypatch.setattr(export, "_build_styled_excel", slow_build)

    async def main():
        start = time.monotonic()

        async def probe():
            await asyncio.sleep(0.05)
            return time.monotonic() - start

        _, probe_elapsed = await asyncio.gather(
            export.export_to_excel({"filename": "t", "columns": [], "rows": []}), probe(),
        )
        return probe_elapsed
    assert asyncio.run(main()) < 0.3


def test_styled_rows_keep_values_and_colors():
    # 행 번호를 직접 세도록 바꾼 뒤에도 값·행 배경·글자색이 제자리에 들어가야 한다.
    from openpyxl import load_workbook
    out = export._build_styled_excel({
        "columns": [{"header": "a", "width": 10}, {"header": "b", "width": 10}],
        "rows": [
            {"values": ["x1", "y1"], "rowBg": "#FEF3C7", "cellFontColors": ["#B91C1C", None]},
            {"values": ["x2", "y2"], "rowBg": None, "cellFontColors": []},
        ],
    })
    ws = load_workbook(BytesIO(out.getvalue())).active
    assert [[c.value for c in r] for r in ws.iter_rows()] == [["a", "b"], ["x1", "y1"], ["x2", "y2"]]
    assert ws.cell(2, 2).fill.fgColor.rgb == "00FEF3C7" and ws.cell(2, 1).font.color.rgb == "00B91C1C"
    assert ws.cell(3, 1).fill.fill_type is None and not ws.cell(2, 2).font.b  # 글자색 없는 칸은 굵게·색 지정 안 함
