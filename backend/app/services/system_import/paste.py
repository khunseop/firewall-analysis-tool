"""시스템 현황 엑셀을 복사해 붙여넣은 텍스트 → DashboardRow 목록.

대시보드 서버(`/api/assets`) 없이도 같은 미리보기를 쓰기 위한 입력 경로다. 해석 규칙은
대시보드의 붙여넣기 파서와 같다: 열 위치(A~AP, 42열) 기준, 처음 10행 안에서 머리글을 자동으로 찾고,
셀 안 줄바꿈은 엑셀이 큰따옴표로 감싸 복사한 것을 그대로 읽는다.
"""
import csv
import io

from app.schemas.system_import import DashboardRow

# 현황 파일의 열 순서 (A~AP). 키는 대시보드 API 필드명과 같다 — FAT는 DashboardRow에 있는 키만 쓴다.
COLUMNS: list[tuple[str, str]] = [
    ("status", "Status"), ("category", "구분"), ("classification", "분류"), ("product_group", "제품군"),
    ("target", "대상"), ("hostname", "Hostname"), ("task_name", "업무명"), ("vendor", "벤더"),
    ("model", "모델명"), ("ip", "IP"), ("serial", "Serial"), ("itrm_no", "ITRM 자원번호"),
    ("intro_date", "도입일"), ("link_schedule", "연동일정"), ("os_install_date", "OS 설치일"),
    ("os_name", "OS Name"), ("os_version", "OS Version"), ("kernel_version", "Kernel Version"),
    ("app_version", "Rev/App. Version"), ("business_owner", "현업담당자"), ("manager_main", "담당자(정)"),
    ("manager_sub", "담당자(부)"), ("region", "지역"), ("building", "설치동"), ("floor", "설치층"),
    ("room", "설치Room"), ("coord_x", "X좌표"), ("coord_y", "Y좌표"), ("coord_z", "Z좌표"),
    ("disaster_grade", "재해등급"), ("availability_grade", "가용성등급"), ("remarks", "비고"),
    ("ad_applied", "AD적용"), ("dr_applied", "DR적용"), ("siem_link", "SIEM 연동"), ("fpms_link", "FPMS 연동"),
    ("nms_link", "NMS연동"), ("srm_splunk_link", "SRM Splunk연동"), ("srm_splunk_index", "SRM Splunk index"),
    ("lbms_link", "LBMS 연동"), ("ssl_nms_link", "SSL NMS 연동"), ("diagram_link", "구성도 링크"),
]
COLUMN_LABELS = [label for _, label in COLUMNS]
NUM_COLUMNS = len(COLUMNS)  # 42
_USED = {i: key for i, (key, _) in enumerate(COLUMNS) if key in DashboardRow.model_fields}
_HEADER_MIN_MATCHES = 10


class PasteParseError(Exception):
    """붙여넣은 내용에서 장비 행을 하나도 읽지 못한 경우."""


def _squash(text: str) -> str:
    return "".join((text or "").split()).lower()


def _is_blank(row: list[str]) -> bool:
    return not any(c.strip() for c in row)


def _header_mismatches(row: list[str]) -> list[str]:
    out = []
    for i, label in enumerate(COLUMN_LABELS):
        actual = row[i].strip() if i < len(row) else ""
        if _squash(actual) != _squash(label):
            out.append(f"{i + 1}번째 열: 기대 '{label}' / 실제 '{actual}'")
    return out


def parse_pasted_text(text: str) -> tuple[list[DashboardRow], list[str]]:
    """(행 목록, 경고 목록). 읽은 행이 없으면 PasteParseError."""
    grid = list(csv.reader(io.StringIO((text or "").lstrip("﻿"), newline=""), delimiter="\t"))
    warnings: list[str] = []

    header_idx = next(
        (i for i, row in enumerate(grid[:10])
         if sum(1 for j, label in enumerate(COLUMN_LABELS) if j < len(row) and _squash(row[j]) == _squash(label)) >= _HEADER_MIN_MATCHES),
        None,
    )
    if header_idx is None:
        warnings.append("머리글 줄을 찾지 못해 A열부터 현황 파일 열 순서대로 읽었습니다. 머리글 줄까지 함께 복사하는 것을 권장합니다.")
        data = grid
    else:
        mismatches = _header_mismatches(grid[header_idx])
        if mismatches:
            more = f" 외 {len(mismatches) - 5}건" if len(mismatches) > 5 else ""
            warnings.append(f"머리글이 현황 파일 정의와 다릅니다 → {'; '.join(mismatches[:5])}{more}")
        data = grid[header_idx + 1:]

    data = [r for r in data if not _is_blank(r)]
    widths = {len(r) for r in data}
    if widths and max(widths) != NUM_COLUMNS:
        warnings.append(
            f"붙여넣은 열 수가 {max(widths)}개입니다 (기대: {NUM_COLUMNS}개, A~AP). 열 위치가 어긋나지 않았는지 확인하세요."
        )

    rows = [
        DashboardRow(**{key: (row[i].strip() or None) for i, key in _USED.items() if i < len(row)})
        for row in data
    ]
    if not rows:
        raise PasteParseError("붙여넣은 내용에서 장비 행을 찾지 못했습니다. 현황 파일의 A~AP 열을 복사해 붙여넣으세요.")
    return rows, warnings
