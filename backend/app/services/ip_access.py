"""접속 IP 제한(IP 허용 목록).

- 허용 목록은 `ip_access_rules` 표, 켜짐 여부는 settings의 `ip_acl_enabled` 키.
- 판정은 메모리의 `state`로 한다. 저장 API가 저장 직후 `reload_state`로 바로 갱신하고, 서버 시작 때 한 번 읽는다.
- 접속 IP는 ASGI `scope["client"]`(TCP 접속 상대)만 본다. X-Forwarded-For 같은 헤더는 위조할 수 있어 보지 않는다.
  그래서 Vite 개발 서버나 리버스 프록시를 거치면 모든 요청이 127.0.0.1로 보여 제한이 효과가 없다.
- 이 PC 자신(127.0.0.0/8, ::1)은 항상 허용한다.
"""
import asyncio
import ipaddress
import json
import logging
import time
from typing import Callable, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

ENABLED_KEY = "ip_acl_enabled"
MAX_RULES = 500
MAX_DESCRIPTION = 200
_LOOPBACK = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))


# ── 입력 검증·판정 (순수 함수) ─────────────────────────────

def normalize_cidr(value: str) -> str:
    """'10.1.2.3' → '10.1.2.3/32', '192.168.1.77/24' → '192.168.1.0/24'. 잘못된 값이면 ValueError."""
    text = (value or "").strip()
    if not text:
        raise ValueError("빈 값은 쓸 수 없습니다.")
    try:
        return str(ipaddress.ip_network(text, strict=False))
    except ValueError:
        raise ValueError(f"'{text}'은(는) IP 주소나 대역(CIDR) 형식이 아닙니다. 예: 10.1.2.3, 10.1.0.0/16")


def normalize_rules(rules: Iterable[dict]) -> list[dict]:
    """[{cidr, description}] → 정규화·중복 제거한 목록(처음 나온 설명 유지). 잘못된 줄이나 개수 초과면 ValueError."""
    seen: dict[str, dict] = {}
    for i, rule in enumerate(rules, start=1):
        try:
            cidr = normalize_cidr(rule.get("cidr", ""))
        except ValueError as e:
            raise ValueError(f"{i}번째 줄: {e}")
        if cidr not in seen:
            seen[cidr] = {"cidr": cidr, "description": (rule.get("description") or "").strip()[:MAX_DESCRIPTION]}
    if len(seen) > MAX_RULES:
        raise ValueError(f"허용 목록은 최대 {MAX_RULES}줄까지 등록할 수 있습니다.")
    return list(seen.values())


def to_networks(cidrs: Iterable[str]) -> list:
    return [ipaddress.ip_network(c, strict=False) for c in cidrs]


def _parse_ip(ip: Optional[str]):
    if not ip:
        return None
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    # IPv6 소켓으로 받은 IPv4 접속(::ffff:10.1.2.3)은 IPv4로 본다
    if addr.version == 6 and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def is_allowed(ip: Optional[str], networks: list) -> bool:
    """이 PC 자신은 항상 허용. IP를 알 수 없으면 거부."""
    addr = _parse_ip(ip)
    if addr is None:
        return False
    if any(addr in net for net in _LOOPBACK if net.version == addr.version):
        return True
    return any(addr in net for net in networks if net.version == addr.version)


# ── 메모리 상태 ──────────────────────────────────────────

class IpAccessState:
    def __init__(self) -> None:
        self.enabled = False
        self.networks: list = []

    def set(self, enabled: bool, cidrs: Iterable[str]) -> None:
        networks = to_networks(cidrs)
        # 두 값을 한 번에 바꿔, 중간 상태(켜짐 + 빈 목록)가 보이지 않게 한다
        self.networks, self.enabled = networks, bool(enabled)

    def allows(self, ip: Optional[str]) -> bool:
        return not self.enabled or is_allowed(ip, self.networks)


state = IpAccessState()


async def load_config(db: AsyncSession) -> tuple[bool, list]:
    """(켜짐 여부, 규칙 행 목록)."""
    from app.models.ip_access_rule import IpAccessRule
    from app.models.settings import Settings

    setting = await db.get(Settings, ENABLED_KEY)
    enabled = bool(setting and (setting.value or "").strip().lower() == "true")
    rows = (await db.execute(select(IpAccessRule).order_by(IpAccessRule.id))).scalars().all()
    return enabled, list(rows)


async def reload_state(db: AsyncSession) -> None:
    enabled, rows = await load_config(db)
    state.set(enabled, [r.cidr for r in rows])


async def load_state_on_startup() -> None:
    """서버 시작 때 한 번. 표가 아직 없으면(마이그레이션 전) 꺼진 채로 시작한다."""
    from app.db.session import SessionLocal

    try:
        async with SessionLocal() as db:
            await reload_state(db)
    except Exception as e:
        state.set(False, [])
        logger.warning(f"접속 IP 제한 설정을 읽지 못해 꺼진 상태로 시작합니다(마이그레이션 필요할 수 있음): {e}")
        return
    if state.enabled:
        logger.info(f"접속 IP 제한 켜짐: 허용 대역 {len(state.networks)}개")


# ── 차단 기록 ────────────────────────────────────────────

class BlockLogThrottle:
    """같은 IP의 차단 기록은 일정 간격에 한 번만 남긴다(활동 로그가 넘치지 않게)."""

    def __init__(self, interval_seconds: float = 600, clock: Callable[[], float] = time.monotonic) -> None:
        self._interval = interval_seconds
        self._clock = clock
        self._last: dict[str, float] = {}

    def should_log(self, ip: str) -> bool:
        now = self._clock()
        last = self._last.get(ip)
        if last is not None and now - last < self._interval:
            return False
        if len(self._last) > 10_000:  # 무작위 IP로 메모리를 채우지 못하게
            self._last.clear()
        self._last[ip] = now
        return True


_throttle = BlockLogThrottle()
_pending_logs: set = set()


async def _write_block_log(ip: str, path: str) -> None:
    from app.db.session import SessionLocal
    from app.services.audit_log import log_activity

    try:
        async with SessionLocal() as db:
            await log_activity(
                db,
                title="접속 차단",
                message=f"허용 목록에 없는 IP {ip}의 접속을 막았습니다 (요청: {path[:200]}). 같은 IP는 10분에 한 번만 기록합니다.",
                type="warning",
                category="auth",
            )
    except Exception as e:
        logger.warning(f"접속 차단 기록 실패: {e}")


def record_block(ip: str, path: str) -> None:
    logger.warning(f"[ip-acl] blocked {ip} {path[:200]}")
    if not _throttle.should_log(ip):
        return
    task = asyncio.get_running_loop().create_task(_write_block_log(ip, path))
    _pending_logs.add(task)
    task.add_done_callback(_pending_logs.discard)


# ── ASGI 미들웨어 ─────────────────────────────────────────

def _emergency_disabled() -> bool:
    from app.core.config import settings
    return bool(settings.IP_ACL_DISABLED)


class IpAccessMiddleware:
    """http·websocket 요청을 인증보다 먼저 검사한다. 가장 바깥 미들웨어로 등록할 것."""

    def __init__(self, app, state: IpAccessState = state,
                 emergency_disabled: Callable[[], bool] = _emergency_disabled,
                 on_block: Callable[[str, str], None] = record_block) -> None:
        self.app = app
        self.state = state
        self.emergency_disabled = emergency_disabled
        self.on_block = on_block

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket") or not self.state.enabled or self.emergency_disabled():
            return await self.app(scope, receive, send)
        client = scope.get("client")
        ip = client[0] if client else None
        if self.state.allows(ip):
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        self.on_block(ip or "알 수 없음", path)
        if scope["type"] == "websocket":
            await receive()  # websocket.connect
            await send({"type": "websocket.close", "code": 1008})
            return
        if path.startswith("/api/"):
            body = json.dumps({"detail": f"허용되지 않은 IP({ip})에서의 접속입니다."}, ensure_ascii=False).encode()
            content_type = b"application/json"
        else:
            body = (f"이 PC({ip})는 FAT 접속이 허용되지 않았습니다. "
                    "관리자에게 접속 허용 목록에 추가해 달라고 요청하세요.").encode()
            content_type = b"text/plain; charset=utf-8"
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", content_type), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
