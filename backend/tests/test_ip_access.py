"""접속 IP 제한(IP 허용 목록): 입력 검증, 미들웨어 허용/차단, 잠김 방지, 관리자 전용."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.db.session import Base
from app.services import ip_access as ipa


# ── 입력 검증 ──────────────────────────────────────────────

def test_normalize_rules_accepts_ip_and_cidr_and_dedupes():
    rules = ipa.normalize_rules([
        {"cidr": " 10.1.2.3 ", "description": "내 PC"},
        {"cidr": "10.1.0.0/16", "description": "사무실"},
        {"cidr": "10.1.2.3/32", "description": "중복"},
        {"cidr": "192.168.1.77/24", "description": "호스트 비트 정리"},
        {"cidr": "2001:db8::1", "description": "v6"},
    ])
    assert [r["cidr"] for r in rules] == ["10.1.2.3/32", "10.1.0.0/16", "192.168.1.0/24", "2001:db8::1/128"]
    assert rules[0]["description"] == "내 PC"


@pytest.mark.parametrize("bad", ["", "abc", "10.0.0.0/33", "999.1.1.1", "10.0.0.1-10.0.0.5"])
def test_normalize_rules_rejects_invalid(bad):
    with pytest.raises(ValueError):
        ipa.normalize_rules([{"cidr": bad, "description": ""}])


def test_normalize_rules_limits_count():
    too_many = [{"cidr": f"10.0.{i // 256}.{i % 256}", "description": ""} for i in range(ipa.MAX_RULES + 1)]
    with pytest.raises(ValueError):
        ipa.normalize_rules(too_many)


def test_is_allowed_loopback_and_matching():
    nets = ipa.to_networks(["10.1.0.0/16"])
    assert ipa.is_allowed("10.1.9.9", nets)
    assert not ipa.is_allowed("10.2.0.1", nets)
    assert ipa.is_allowed("127.0.0.1", [])
    assert ipa.is_allowed("::1", [])
    assert not ipa.is_allowed(None, nets)
    assert not ipa.is_allowed("not-an-ip", nets)


# ── 미들웨어 ──────────────────────────────────────────────

async def _inner_app(scope, receive, send):
    if scope["type"] == "http":
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})
    elif scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.accept"})


def _call(mw, scope_type, client_ip, path="/api/v1/devices/"):
    sent = []
    msgs = [{"type": "websocket.connect"}] if scope_type == "websocket" else [{"type": "http.request", "body": b""}]

    async def receive():
        return msgs.pop(0) if msgs else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": scope_type, "path": path, "client": (client_ip, 50000) if client_ip else None, "headers": []}
    asyncio.run(mw(scope, receive, send))
    return sent


def _mw(enabled, cidrs, emergency=False):
    state = ipa.IpAccessState()
    state.set(enabled, cidrs)
    return ipa.IpAccessMiddleware(_inner_app, state=state, emergency_disabled=lambda: emergency, on_block=lambda ip, path: None)


def test_middleware_passes_everything_when_disabled():
    sent = _call(_mw(False, []), "http", "10.9.9.9")
    assert sent[0]["status"] == 200


def test_middleware_allows_listed_and_blocks_others():
    mw = _mw(True, ["10.1.0.0/16"])
    assert _call(mw, "http", "10.1.2.3")[0]["status"] == 200
    blocked = _call(mw, "http", "10.2.0.1")
    assert blocked[0]["status"] == 403
    assert b"application/json" in dict(blocked[0]["headers"])[b"content-type"]


def test_middleware_blocks_page_with_short_text():
    blocked = _call(_mw(True, ["10.1.0.0/16"]), "http", "10.2.0.1", path="/dashboard")
    assert blocked[0]["status"] == 403
    assert b"text/plain" in dict(blocked[0]["headers"])[b"content-type"]


def test_middleware_always_allows_loopback():
    assert _call(_mw(True, []), "http", "127.0.0.1")[0]["status"] == 200


def test_middleware_blocks_websocket_before_accept():
    mw = _mw(True, ["10.1.0.0/16"])
    assert _call(mw, "websocket", "10.1.0.5", path="/api/v1/ws/sync-status")[0]["type"] == "websocket.accept"
    blocked = _call(mw, "websocket", "10.2.0.5", path="/api/v1/ws/sync-status")
    assert blocked[0]["type"] == "websocket.close"


def test_middleware_ignores_x_forwarded_for():
    mw = _mw(True, ["10.1.0.0/16"])
    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(m):
        sent.append(m)

    scope = {"type": "http", "path": "/api/v1/x", "client": ("10.2.0.1", 1),
             "headers": [(b"x-forwarded-for", b"10.1.0.1")]}
    asyncio.run(mw(scope, receive, send))
    assert sent[0]["status"] == 403


def test_middleware_emergency_flag_turns_it_off():
    assert _call(_mw(True, ["10.1.0.0/16"], emergency=True), "http", "10.2.0.1")[0]["status"] == 200


def test_block_log_throttle_per_ip():
    t = [0.0]
    throttle = ipa.BlockLogThrottle(interval_seconds=600, clock=lambda: t[0])
    assert throttle.should_log("10.2.0.1")
    assert not throttle.should_log("10.2.0.1")
    assert throttle.should_log("10.2.0.2")
    t[0] = 601
    assert throttle.should_log("10.2.0.1")


# ── API (관리자 전용, 잠김 방지, 저장·불러오기) ─────────────────

ADMIN = SimpleNamespace(id=1, username="admin", is_admin=True)


def _run(scenario):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with maker() as db:
                return await scenario(db)
        finally:
            await engine.dispose()
    return asyncio.run(main())


def _req(ip):
    return SimpleNamespace(client=SimpleNamespace(host=ip))


def test_require_admin_rejects_normal_user():
    from app.core.auth import require_admin
    with pytest.raises(HTTPException) as exc:
        require_admin(SimpleNamespace(is_admin=False))
    assert exc.value.status_code == 403


def test_put_rejects_when_requester_ip_not_in_list():
    from app.api.api_v1.endpoints import access_control as ep

    async def scenario(db):
        body = ep.AccessControlUpdate(enabled=True, rules=[{"cidr": "10.1.0.0/16", "description": ""}])
        with pytest.raises(HTTPException) as exc:
            await ep.update_access_control(body, _req("10.2.0.1"), db, ADMIN)
        return exc.value

    exc = _run(scenario)
    assert exc.status_code == 422


def test_put_saves_and_reloads_state_and_logs_change():
    from sqlalchemy import select

    from app.api.api_v1.endpoints import access_control as ep
    from app.models.notification_log import NotificationLog

    async def scenario(db):
        body = ep.AccessControlUpdate(enabled=True, rules=[
            {"cidr": "10.1.2.3", "description": "내 PC"}, {"cidr": "10.9.0.0/16", "description": "사무실"}])
        saved = await ep.update_access_control(body, _req("10.1.2.3"), db, ADMIN)
        got = await ep.read_access_control(_req("10.1.2.3"), db, ADMIN)
        logs = (await db.execute(select(NotificationLog))).scalars().all()
        return saved, got, logs

    saved, got, logs = _run(scenario)
    assert saved["enabled"] is True
    assert [r["cidr"] for r in got["rules"]] == ["10.1.2.3/32", "10.9.0.0/16"]
    assert got["my_ip"] == "10.1.2.3"
    assert got["rules"][0]["created_by"] == "admin"
    assert ipa.state.enabled and ipa.state.allows("10.9.1.1") and not ipa.state.allows("10.8.1.1")
    assert any("10.9.0.0/16" in (l.message or "") for l in logs)
    ipa.state.set(False, [])


def test_put_disable_is_always_allowed():
    from app.api.api_v1.endpoints import access_control as ep

    async def scenario(db):
        body = ep.AccessControlUpdate(enabled=False, rules=[])
        return await ep.update_access_control(body, _req("10.2.0.1"), db, ADMIN)

    assert _run(scenario)["enabled"] is False


def test_put_invalid_cidr_returns_422():
    from app.api.api_v1.endpoints import access_control as ep

    async def scenario(db):
        body = ep.AccessControlUpdate(enabled=False, rules=[{"cidr": "abc", "description": ""}])
        with pytest.raises(HTTPException) as exc:
            await ep.update_access_control(body, _req("127.0.0.1"), db, ADMIN)
        return exc.value

    assert _run(scenario).status_code == 422


def test_general_settings_endpoint_refuses_acl_key():
    from app import schemas
    from app.api.api_v1.endpoints import settings as settings_ep

    async def scenario(db):
        with pytest.raises(HTTPException) as exc:
            await settings_ep.update_setting(ipa.ENABLED_KEY, schemas.SettingsUpdate(value="false"), db)
        return exc.value

    assert _run(scenario).status_code == 403


def test_emergency_flag_default_off():
    from app.core.config import Settings
    assert Settings.model_fields["IP_ACL_DISABLED"].default is False


# ── 실제 앱 연결: 인증보다 먼저 막히는지, WebSocket도 막히는지 ─────────

def test_real_app_blocks_before_auth_and_on_websocket(monkeypatch):
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    from app.main import app

    blocked = []
    # 차단 기록은 실제 DB에 쓰므로 시험에서는 기록 대신 모아만 둔다
    monkeypatch.setattr(ipa, "_throttle", SimpleNamespace(should_log=lambda ip: blocked.append(ip) and False))
    ipa.state.set(True, ["10.1.0.0/16"])
    try:
        outside = TestClient(app, client=("10.2.0.1", 50000))
        r = outside.get("/api/v1/devices/")
        assert r.status_code == 403  # 인증(401)보다 먼저 막힘
        assert "10.2.0.1" in r.json()["detail"]
        assert outside.get("/dashboard").status_code == 403
        with pytest.raises(WebSocketDisconnect) as exc:
            with outside.websocket_connect("/api/v1/ws/sync-status"):
                pass
        assert exc.value.code == 1008

        assert blocked == ["10.2.0.1"] * 3
        inside = TestClient(app, client=("10.1.5.5", 50000))
        assert inside.get("/api/v1/devices/").status_code == 401  # 통과해서 인증 검사로 감
    finally:
        ipa.state.set(False, [])

