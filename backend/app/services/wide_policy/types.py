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


def _sorted_or_none(s: Optional[set]) -> Optional[list]:
    return None if s is None else sorted(s)


def _set_or_none(v: Optional[list]) -> Optional[set]:
    return None if v is None else set(v)


@dataclass
class PolicyScope:
    src: list[tuple[int, int]] = field(default_factory=list)
    dst: list[tuple[int, int]] = field(default_factory=list)
    services: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    service_any: bool = False
    app_default: bool = False
    applications: Optional[set[str]] = None
    from_zones: Optional[set[str]] = None
    to_zones: Optional[set[str]] = None
    unknown_tokens: list[str] = field(default_factory=list)
    rule_name: str = ""
    user: str = ""
    log_setting: str = ""
    # 원 정책의 존 문자열 그대로(NGF 분석정책 존에 씀; 범위 검사는 from_zones/to_zones)
    from_zone: str = ""
    to_zone: str = ""
    # 원 정책 서비스 칸에 적힌 이름 그대로(서비스 한도를 넘을 때 통째로 씀)
    service_tokens: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "src": [list(r) for r in self.src],
            "dst": [list(r) for r in self.dst],
            "services": {p: [list(r) for r in rs] for p, rs in self.services.items()},
            "service_any": self.service_any,
            "app_default": self.app_default,
            "applications": _sorted_or_none(self.applications),
            "from_zones": _sorted_or_none(self.from_zones),
            "to_zones": _sorted_or_none(self.to_zones),
            "unknown_tokens": list(self.unknown_tokens),
            "rule_name": self.rule_name,
            "user": self.user,
            "log_setting": self.log_setting,
            "from_zone": self.from_zone,
            "to_zone": self.to_zone,
            "service_tokens": list(self.service_tokens),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PolicyScope":
        return cls(
            src=[(int(a), int(b)) for a, b in d["src"]],
            dst=[(int(a), int(b)) for a, b in d["dst"]],
            services={p: [(int(a), int(b)) for a, b in rs] for p, rs in d["services"].items()},
            service_any=d["service_any"],
            app_default=d["app_default"],
            applications=_set_or_none(d["applications"]),
            from_zones=_set_or_none(d["from_zones"]),
            to_zones=_set_or_none(d["to_zones"]),
            unknown_tokens=list(d["unknown_tokens"]),
            rule_name=d["rule_name"],
            user=d["user"],
            log_setting=d["log_setting"],
            from_zone=d.get("from_zone", ""),
            to_zone=d.get("to_zone", ""),
            service_tokens=list(d.get("service_tokens", [])),
        )


@dataclass
class Limits:
    """객체 한도 맞추기 옵션(프로젝트 단위). 객체 수 = 정책 1개의 출발지+목적지 리터럴 개수."""
    max_objects: int = 500
    max_split: int = 5
    auto_widen: bool = True
    max_services: int = 60  # 정책 1개의 서비스 리터럴 개수 한도(NGF 칸 한도와 같음)
    class_c: bool = True  # 로그 IP 대신 /24(C클래스) 단위로 연다(원 정책 범위로 잘라서)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Limits":
        def _int(key: str, lo: int, hi: int, default: int) -> int:
            v = d.get(key, default)
            return v if type(v) is int and lo <= v <= hi else default

        base = cls()
        a = d.get("auto_widen", base.auto_widen)
        c = d.get("class_c", base.class_c)
        return cls(
            max_objects=_int("max_objects", 2, 100000, base.max_objects),
            max_split=_int("max_split", 1, 20, base.max_split),
            auto_widen=a if isinstance(a, bool) else base.auto_widen,
            max_services=_int("max_services", 1, 1000, base.max_services),
            class_c=c if isinstance(c, bool) else base.class_c,
        )


@dataclass
class Candidate:
    name: str
    group: str
    from_zone: str
    to_zone: str
    sources: list[str]
    destinations: list[str]
    services: list[str]
    applications: list[str]
    flow_count: int
    src_before: int
    dst_before: int
    widened: bool  # prefix < 24
    base_policy: str
    prefix: int = 24  # 32 = 단일 IP, 24 = /24, 23..16 = 넓힘
    part: int = 1
    parts: int = 1
    over_limit: bool = False
    services_widened: bool = False  # 서비스 한도를 넘어 범위·원 정책 서비스로 넓힘

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Candidate":
        return cls(**{**d, **{k: list(d[k]) for k in ("sources", "destinations", "services", "applications")}})


@dataclass
class VerifyResult:
    missing: list[Flow] = field(default_factory=list)
    over: list[tuple[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "missing": [f.to_dict() for f in self.missing],
            "over": [list(o) for o in self.over],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "VerifyResult":
        return cls(
            missing=[Flow.from_dict(f) for f in d["missing"]],
            over=[(n, r) for n, r in d["over"]],
        )
