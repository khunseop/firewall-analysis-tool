"""pandas 3에서 DataFrame.applymap이 제거되어 신청정보 파싱(Task 2)·MIS ID 매핑(Task 5)이 항상 실패했다.
requirements.txt가 pandas 버전을 고정하지 않으므로, 제거된 API를 다시 쓰지 않도록 막는다."""
import pathlib

import pandas as pd


def test_dataframe_map_replaces_applymap():
    df = pd.DataFrame({"a": ["x\x07y", 1]})
    assert df.map(lambda v: v.replace("\x07", "") if isinstance(v, str) else v)["a"].tolist() == ["xy", 1]


def test_no_applymap_in_app():
    app_dir = pathlib.Path(__file__).resolve().parents[1] / "app"
    offenders = [str(p) for p in app_dir.rglob("*.py") if ".applymap(" in p.read_text(encoding="utf-8")]
    assert offenders == []
