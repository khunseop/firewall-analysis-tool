from typing import List, Optional

from pydantic import BaseModel, Field


class PolicyCompareRequest(BaseModel):
    """A 1개와 B 1~50개. 음수 id는 편집모드의 대기 신규 정책."""
    a_id: int
    b_ids: List[int] = Field(min_length=1, max_length=50)
    # 편집모드면 True(대기 변경 반영), 일반 모드면 False(화면과 같은 동기화 기준 값)
    apply_pending: bool = True


class PolicyRef(BaseModel):
    id: int
    rule_name: str
    seq: Optional[int] = None
    pending_status: Optional[str] = None


class SourcedValue(BaseModel):
    value: str
    sources: List[int]


class NameDiff(BaseModel):
    only_a: List[str]
    common: List[SourcedValue]
    only_b: List[SourcedValue]


class RangeDiff(NameDiff):
    unresolved_a: List[str]
    unresolved_b: List[SourcedValue]


class FieldDiff(BaseModel):
    field: str
    label: str
    same: bool
    names: NameDiff
    ranges: Optional[RangeDiff] = None


class PolicyCompareResult(BaseModel):
    a: PolicyRef
    b: List[PolicyRef]
    fields: List[FieldDiff]
