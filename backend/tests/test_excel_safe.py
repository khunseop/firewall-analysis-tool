"""엑셀에 쓸 수 없는 값(제어문자 등) 하나 때문에 내보내기 전체가 실패하던 문제.
장비에서 수집한 설명·이름에 보이지 않는 제어문자(예: 줄바꿈이 \\x0b로 들어온 경우)가 섞일 수 있다."""
import io

import pandas as pd
from openpyxl import load_workbook

from app.api.api_v1.endpoints import export
from app.core.excel_safe import excel_safe, excel_safe_df


def test_excel_safe_values():
    assert excel_safe("설명\x0b둘째 줄") == "설명 둘째 줄"
    assert excel_safe("a\x00b") == "a b"
    assert excel_safe("탭\t줄바꿈\n유지") == "탭\t줄바꿈\n유지"   # 엑셀이 받는 공백 문자는 그대로
    assert excel_safe({"k": 1}) == '{"k": 1}' and excel_safe([1, 2]) == "[1, 2]"
    assert excel_safe(3) == 3 and excel_safe(None) is None


def test_excel_safe_df():
    df = excel_safe_df(pd.DataFrame({"a": ["x\x0by", None], "n": [1, 2]}))
    assert df["a"].tolist()[0] == "x y" and df["n"].tolist() == [1, 2]


def _cells(out):
    return [[c.value for c in r] for r in load_workbook(io.BytesIO(out.getvalue())).active.iter_rows()]


def test_styled_export_survives_control_chars_and_objects():
    out = export._build_styled_excel({
        "columns": [{"header": "설명\x1b", "width": 10}, {"header": "b", "width": 10}],
        "rows": [{"values": ["설명\x0b둘째", ["x", "y"]], "rowBg": None, "cellFontColors": []}],
    })
    assert _cells(out) == [["설명 ", "b"], ["설명 둘째", '["x", "y"]']]


def test_flat_export_survives_control_chars():
    out = export._build_flat_excel({"data": [{"설명": "a\x00b"}]})
    assert _cells(out) == [["설명"], ["a b"]]
