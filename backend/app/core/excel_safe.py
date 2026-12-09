"""엑셀(openpyxl)에 쓸 수 없는 값을 쓸 수 있게 바꾼다.

장비에서 수집한 설명·이름에는 보이지 않는 제어문자(\\x00~\\x1f 중 탭·줄바꿈 제외)가 섞일 수 있는데,
openpyxl은 이런 값이 하나라도 있으면 IllegalCharacterError로 파일 전체 생성을 포기한다.
DB 데이터를 엑셀로 내보내는 모든 지점에서 이 함수를 거친다.
"""
import json
from typing import Any

import pandas as pd
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE


def excel_safe(value: Any) -> Any:
    """문자열의 제어문자는 공백으로, 리스트·딕셔너리는 JSON 문자열로. 그 밖의 값은 그대로."""
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub(" ", value)
    if isinstance(value, (list, dict)):
        return ILLEGAL_CHARACTERS_RE.sub(" ", json.dumps(value, ensure_ascii=False))
    return value


def excel_safe_df(df: pd.DataFrame) -> pd.DataFrame:
    """문자열이 들어 있을 수 있는 열(object·문자열 dtype — pandas 3은 문자열 열이 'str')만 정리한 사본.
    열 이름도 정리한다."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_object_dtype(out[col]) or pd.api.types.is_string_dtype(out[col]):
            out[col] = out[col].map(excel_safe)
    out.columns = [excel_safe(c) for c in out.columns]
    return out
