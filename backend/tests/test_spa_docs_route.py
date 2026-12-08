"""앱 내 가이드(/docs/...)는 SPA 라우트라 새로고침·직접 진입 시 index.html로 폴백되어야 한다.

Swagger UI가 /docs를 쓰던 시절에는 /docs* 전체가 SPA 폴백·인증에서 빠져 있어 404 JSON이 나왔다.
"""
from starlette.testclient import TestClient

import app.main as main


def _client(monkeypatch, tmp_path, logged_in: bool) -> TestClient:
    (tmp_path / "index.html").write_text("<html>spa</html>", encoding="utf-8")
    monkeypatch.setattr(main, "REACT_DIST_DIR", tmp_path)
    monkeypatch.setattr(main, "decode_token", lambda t: "admin" if logged_in else None)
    client = TestClient(main.app)
    client.cookies.set("access_token", "x")
    return client


def test_in_app_doc_route_falls_back_to_spa(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, logged_in=True)
    for path in ("/docs", "/docs/policy-search"):
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 200, path
        assert "spa" in res.text, path


def test_in_app_doc_route_requires_login(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, logged_in=False)
    res = client.get("/docs/policy-search", follow_redirects=False)
    assert res.status_code in (302, 307)
    assert "/login" in res.headers["location"]


def test_swagger_moved_under_api():
    assert main.SWAGGER_UI_HTML_PATH == "/api/docs"
