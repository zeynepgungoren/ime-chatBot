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
    monkeypatch.setattr(main, "record_question", lambda *args, **kw: logged.append(args))
    # Gerçek fonksiyon geçmiş yoksa dil modelini çağırmaz; geçmiş varsa testler taklit eder
    monkeypatch.setattr(main, "condense_question",
                        lambda q, h: q if not h else "Makine Mühendisliği için İME kontenjanı kaç?")
    monkeypatch.setattr(main, "chat_rate_limiter", SlidingWindowRateLimiter([(60, 100)]))
    suggested_for = []  # suggest_faq'a gelen vektörler; varsayılan: öneri yok
    monkeypatch.setattr(main, "suggest_faq", lambda db, vec: suggested_for.append(vec) or [])
    main.app.dependency_overrides[main.get_db] = lambda: None
    c = TestClient(main.app)  # 'with' yok: gece zamanlayıcısı başlamaz
    c.logged = logged
    c.suggested_for = suggested_for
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


def test_follow_up_question_is_condensed_before_search_and_logging(client, monkeypatch):
    searched = []
    monkeypatch.setattr(main, "embed_query", lambda q: searched.append(q) or [0.0] * 1024)
    history = [{"question": "Bilgisayar Mühendisliği için İME kontenjanı kaç?",
                "answer": "Normal öğretimde 40 kişidir."}]
    r = client.post("/chat", json={"question": "Peki Makine'de?", "history": history})
    assert r.status_code == 200
    assert searched == ["Makine Mühendisliği için İME kontenjanı kaç?"]
    # SSS'ye "Peki Makine'de?" değil bağımsız hâli girer
    assert client.logged[0][0] == "Makine Mühendisliği için İME kontenjanı kaç?"


def test_question_without_history_is_not_rewritten(client, monkeypatch):
    searched = []
    monkeypatch.setattr(main, "embed_query", lambda q: searched.append(q) or [0.0] * 1024)
    client.post("/chat", json={"question": "AGNO kaç olmalı?"})
    assert searched == ["AGNO kaç olmalı?"]


def test_history_is_limited(client):
    turn = {"question": "s", "answer": "c"}
    assert client.post("/chat", json={"question": "soru", "history": [turn] * 6}).status_code == 422


def test_condense_question_skips_llm_without_history(monkeypatch):
    from app.services import rag_service

    def no_llm():
        raise AssertionError("geçmiş yokken dil modeli çağrılmamalı")

    monkeypatch.setattr(rag_service, "get_groq_client", no_llm)
    assert rag_service.condense_question("AGNO kaç?", []) == "AGNO kaç?"


def test_ui_files_are_revalidated():
    from fastapi.testclient import TestClient

    import app.main as main

    client = TestClient(main.app)
    r = client.get("/static/admin.js")
    assert r.headers["cache-control"] == "no-cache"
    etag = r.headers["etag"]
    assert client.get("/static/admin.js", headers={"If-None-Match": etag}).status_code == 304
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/health").headers


SUGGESTION = {"id": 7, "category": "Takvim", "question": "İME başvuru tarihi ne zaman?",
              "answer": "31 Aralık 2026", "sources": [], "ask_count": 3,
              "last_asked_at": None, "updated_at": None, "is_manual": False}


def test_groq_failure_suggests_similar_faq(client, monkeypatch):
    def boom(*a, **kw):
        raise _groq_error(groq.RateLimitError, 429)

    monkeypatch.setattr(main, "generate_chat_response", boom)
    monkeypatch.setattr(main, "suggest_faq", lambda db, vec: [SUGGESTION])
    r = client.post("/chat", json={"question": "başvuru ne zaman"})
    assert r.status_code == 503  # cevap verilmedi; öneriler cevap yerine geçmez
    body = r.json()
    assert body["suggestions"] == [SUGGESTION]
    assert "benzeyen" in body["detail"]
    assert not client.logged


def test_groq_connection_error_also_suggests(client, monkeypatch):
    def boom(*a, **kw):
        raise groq.APIConnectionError(request=httpx.Request("POST", "https://api.groq.com"))

    monkeypatch.setattr(main, "generate_chat_response", boom)
    r = client.post("/chat", json={"question": "soru"})
    assert r.status_code == 503
    assert r.json()["suggestions"] == []
    assert "yanıt veremiyor" in r.json()["detail"]
    assert len(client.suggested_for) == 1


def test_follow_up_failing_to_condense_searches_last_question(client, monkeypatch):
    embedded = []

    def condense_fails(q, h):
        raise _groq_error(groq.RateLimitError, 429)

    monkeypatch.setattr(main, "condense_question", condense_fails)
    monkeypatch.setattr(main, "embed_query", lambda q: embedded.append(q) or [0.0] * 1024)
    history = [{"question": "Bilgisayar Müh. kontenjanı kaç?", "answer": "40"}]
    r = client.post("/chat", json={"question": "Peki Makine'de?", "history": history})
    assert r.status_code == 503
    assert embedded == ["Peki Makine'de?"]  # geçmiş birleştirilemedi; yalnızca son soru


def test_database_outage_returns_friendly_503(client, monkeypatch):
    from sqlalchemy.exc import OperationalError

    def db_down(*a, **kw):
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(main, "generate_chat_response", db_down)
    r = client.post("/chat", json={"question": "soru"})
    assert r.status_code == 503
    assert r.json() == {"detail": "Sistem şu anda kullanılamıyor. Lütfen birkaç dakika sonra tekrar deneyin."}
