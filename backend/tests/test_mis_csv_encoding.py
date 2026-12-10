"""MIS CSV가 UTF-8·CP949가 아니면(UTF-16, 깨진 바이트 섞임) Task 5가 'cp949' 오류로 실패했다."""
from app.services.deletion_workflow.processors.mis_id_adder import read_mis_csv

CSV = "ruleset_id,mis_id,비고\n101,MIS-1,가나다\n102,MIS-2,라마바\n"


def _check(df):
    assert list(df["ruleset_id"].astype(str)) == ["101", "102"]
    assert list(df["mis_id"]) == ["MIS-1", "MIS-2"]


def test_utf8_bom(tmp_path):
    p = tmp_path / "m.csv"
    p.write_bytes(CSV.encode("utf-8-sig"))
    _check(read_mis_csv(str(p)))


def test_cp949(tmp_path):
    p = tmp_path / "m.csv"
    p.write_bytes(CSV.encode("cp949"))
    df = read_mis_csv(str(p))
    _check(df)
    assert df["비고"][0] == "가나다"


def test_utf16_from_excel_unicode_text(tmp_path):
    p = tmp_path / "m.csv"
    p.write_bytes(CSV.encode("utf-16"))
    _check(read_mis_csv(str(p)))


def test_broken_bytes_still_reads_ids(tmp_path):
    p = tmp_path / "m.csv"
    # UTF-8 본문 중간에 어느 인코딩으로도 해석되지 않는 바이트가 섞인 파일
    p.write_bytes(CSV.encode("utf-8").replace("라마바".encode("utf-8"), b"\xff\xfe\xff"))
    _check(read_mis_csv(str(p)))
