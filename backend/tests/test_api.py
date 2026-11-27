"""API testleri: Groq, embedding ve veritabanı taklit edilir (ağ gerektirmez)."""

import groq
import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.core.rate_limit import SlidingWindowRateLimiter

ANSWER = {"answer": "AGNO en az 2.5 olmalıdır. (İME Uygulama Yönergesi, Madde 11(2)-c)",
          "sources": ["İME Uygulama Yönergesi, Madde 11(2)-c"], "templates": []}


@pytest.fixture
def client(monkeypatch):
    logged = []
    monkeypatch.setattr(main, "embed_query", lambda q: [0.0] * 1024)
    monkeypatch.setattr(main, "generate_chat_response", lambda db, q, query_vec=None, **kw: dict(ANSWER))
    monkeypatch.setattr(main, "log_question", lambda *args, **kw: logged.append(args))
    monkeypatch.setattr(main, "chat_rate_limiter", SlidingWindowRateLimiter([(60, 100)]))
    main.app.dependency_overrides[main.get_db] = lambda: None
    c = TestClient(main.app)  # 'with' yok: gece zamanlayıcısı başlamaz
    c.logged = logged
    yield c
    main.app.dependency_overrides.clear()


def _groq_error(cls, status):
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.groq.com"))
    return cls("hata", response=response, body=None)


def test_chat_returns_answer_and_logs_question(client):
    r = client.post("/chat", json={"question": "  AGNO kaç olmalı?  "})
    assert r.status_code == 200
    assert r.json() == ANSWER
    assert client.logged and client.logged[0][0] == "AGNO kaç olmalı?"  # kırpılmış hâli


@pytest.mark.parametrize("question", ["", "x" * 501])
def test_chat_rejects_empty_or_too_long(client, question):
    assert client.post("/chat", json={"question": question}).status_code == 422


def test_chat_rejects_whitespace_only(client):
    assert client.post("/chat", json={"question": "   "}).status_code == 400


def test_chat_rate_limit(client, monkeypatch):
    monkeypatch.setattr(main, "chat_rate_limiter", SlidingWindowRateLimiter([(60, 2)]))
    codes = [client.post("/chat", json={"question": "soru"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_groq_rate_limit_returns_503_with_message(client, monkeypatch):
    def boom(*a, **kw):
        raise _groq_error(groq.RateLimitError, 429)

    monkeypatch.setattr(main, "generate_chat_response", boom)
    r = client.post("/chat", json={"question": "soru"})
    assert r.status_code == 503
    assert "yoğun" in r.json()["detail"]
    assert not client.logged  # cevap verilemeyen soru kaydedilmez


def test_groq_auth_error_returns_503(client, monkeypatch):
    def boom(*a, **kw):
        raise _groq_error(groq.AuthenticationError, 401)

    monkeypatch.setattr(main, "generate_chat_response", boom)
    assert client.post("/chat", json={"question": "soru"}).status_code == 503


def test_security_headers_on_ui(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_no_cors_for_foreign_origin_by_default(client):
    r = client.post("/chat", json={"question": "soru"}, headers={"Origin": "https://kotu.example"})
    assert "access-control-allow-origin" not in r.headers
