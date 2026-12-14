"""와이드 정책 분석 공용 타입."""

from dataclasses import asdict, dataclass, field
from typing import NamedTuple, Optional


class Flow(NamedTuple):
    src_zone: str
    dst_zone: str
    src_ip: int
    dst_ip: int
    protocol: str
    dst_port: int
    application: str

    def to_dict(self) -> dict:
        return self._asdict()

    @classmethod
    def from_dict(cls, d: dict) -> "Flow":
        return cls(**d)


@dataclass
class ColumnMapping:
    src_ip: str
    dst_ip: str
    protocol: str
    dst_port: str
    src_zone: Optional[str] = None
    dst_zone: Optional[str] = None
    application: Optional[str] = None
    time: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ColumnMapping":
        return cls(**d)


@dataclass
class DedupResult:
    flows: list[Flow] = field(default_factory=list)
    other_protocol: list[Flow] = field(default_factory=list)
    total_rows: int = 0
    bad_rows: int = 0
    bad_examples: list[tuple[int, str]] = field(default_factory=list)
    time_min: Optional[str] = None
    time_max: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "flows": [f.to_dict() for f in self.flows],
            "other_protocol": [f.to_dict() for f in self.other_protocol],
            "total_rows": self.total_rows,
            "bad_rows": self.bad_rows,
            "bad_examples": [list(e) for e in self.bad_examples],
            "time_min": self.time_min,
            "time_max": self.time_max,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "DedupResult":
        return cls(
            flows=[Flow.from_dict(f) for f in d["flows"]],
            other_protocol=[Flow.from_dict(f) for f in d["other_protocol"]],
            total_rows=d["total_rows"],
            bad_rows=d["bad_rows"],
            bad_examples=[(int(n), r) for n, r in d["bad_examples"]],
            time_min=d.get("time_min"),
            time_max=d.get("time_max"),
        )
