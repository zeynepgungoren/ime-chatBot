"""API testleri: Groq, embedding ve veritabanı taklit edilir (ağ gerektirmez)."""

from types import SimpleNamespace

import groq
import httpx
import pytest
from fastapi.testclient import TestClient

import app.api.routes.chat as chat
import app.main as main
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter

ANSWER = {"answer": "AGNO en az 2.5 olmalıdır. (İME Uygulama Yönergesi, Madde 11(2)-c)",
          "sources": ["İME Uygulama Yönergesi, Madde 11(2)-c"], "templates": []}


@pytest.fixture
def client(monkeypatch):
    logged = []
    monkeypatch.setattr(chat, "embed_query", lambda q: [0.0] * 1024)
    monkeypatch.setattr(chat, "generate_chat_response", lambda db, q, query_vec=None, **kw: dict(ANSWER))
    monkeypatch.setattr(chat, "log_question", lambda *args, **kw: logged.append(args))
    # Soru düzeltme (dil modeli) taklit edilir: geçmiş yoksa soru aynen döner
    monkeypatch.setattr(chat, "rewrite_question",
                        lambda q, h: q if not h else "Makine Mühendisliği için İME kontenjanı kaç?")
    monkeypatch.setattr(chat, "chat_rate_limiter", SlidingWindowRateLimiter([(60, 100)]))
    # SSS'de aynı soru yok (varsayılan); SSS'den cevap testleri bunu değiştirir
    faq_checks = []
    monkeypatch.setattr(chat, "find_faq_answer",
                        lambda db, q, vec, use_llm=True: faq_checks.append((q, use_llm)) and None)
    suggested_for = []  # suggest_faq'a gelen vektörler; varsayılan: öneri yok
    monkeypatch.setattr(chat, "suggest_faq", lambda db, vec: suggested_for.append(vec) or [])
    main.app.dependency_overrides[get_db] = lambda: None
    c = TestClient(main.app)  # 'with' yok: gece zamanlayıcısı başlamaz
    c.logged = logged
    c.suggested_for = suggested_for
    c.faq_checks = faq_checks
    yield c
    main.app.dependency_overrides.clear()


def _groq_error(cls, status):
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.groq.com"))
    return cls("hata", response=response, body=None)


def test_chat_returns_answer_and_logs_question(client):
    r = client.post("/chat", json={"question": "  AGNO kaç olmalı?  "})
    assert r.status_code == 200
    # Kaynak, metinde parantez içinde değil yalnızca "Kaynak:" satırında (sources) gösterilir
    assert r.json() == {**ANSWER, "answer": "AGNO en az 2.5 olmalıdır.",
                        "logged_question": "AGNO kaç olmalı?"}
    assert client.logged and client.logged[0][0] == "AGNO kaç olmalı?"  # kırpılmış hâli
    assert client.logged[0][1]["answer"] == ANSWER["answer"]  # kayıtta kaynaklı metin kalır


@pytest.mark.parametrize("question", ["", "x" * 501])
def test_chat_rejects_empty_or_too_long(client, question):
    assert client.post("/chat", json={"question": question}).status_code == 422


def test_chat_rejects_whitespace_only(client):
    assert client.post("/chat", json={"question": "   "}).status_code == 400


def test_chat_rate_limit(client, monkeypatch):
    monkeypatch.setattr(chat, "chat_rate_limiter", SlidingWindowRateLimiter([(60, 2)]))
    codes = [client.post("/chat", json={"question": "soru"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_groq_rate_limit_returns_503_with_message(client, monkeypatch):
    def boom(*a, **kw):
        raise _groq_error(groq.RateLimitError, 429)

    monkeypatch.setattr(chat, "generate_chat_response", boom)
    r = client.post("/chat", json={"question": "soru"})
    assert r.status_code == 503
    assert "yoğun" in r.json()["detail"]
    assert not client.logged  # cevap verilemeyen soru kaydedilmez


def test_groq_auth_error_returns_503(client, monkeypatch):
    def boom(*a, **kw):
        raise _groq_error(groq.AuthenticationError, 401)

    monkeypatch.setattr(chat, "generate_chat_response", boom)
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
    monkeypatch.setattr(chat, "embed_query", lambda q: searched.append(q) or [0.0] * 1024)
    history = [{"question": "Bilgisayar Mühendisliği için İME kontenjanı kaç?",
                "answer": "Normal öğretimde 40 kişidir."}]
    r = client.post("/chat", json={"question": "Peki Makine'de?", "history": history})
    assert r.status_code == 200
    assert searched == ["Makine Mühendisliği için İME kontenjanı kaç?"]
    # SSS'ye "Peki Makine'de?" değil bağımsız hâli girer
    assert client.logged[0][0] == "Makine Mühendisliği için İME kontenjanı kaç?"


def test_question_is_searched_and_logged_as_rewritten(client, monkeypatch):
    searched = []
    monkeypatch.setattr(chat, "embed_query", lambda q: searched.append(q) or [0.0] * 1024)
    monkeypatch.setattr(chat, "rewrite_question", lambda q, h: "Başvuru formunu ne zamana teslim etmeliyim?")
    client.post("/chat", json={"question": "başvuru formunu ne zmana teslm etmeleyim"})
    # Önce yazıldığı gibi SSS'de aranır (birebir), sonra düzeltilmiş hâliyle
    assert searched == ["başvuru formunu ne zmana teslm etmeleyim", "Başvuru formunu ne zamana teslim etmeliyim?"]
    assert client.logged[0][0] == "Başvuru formunu ne zamana teslim etmeliyim?"


def test_history_is_limited(client):
    turn = {"question": "s", "answer": "c"}
    assert client.post("/chat", json={"question": "soru", "history": [turn] * 6}).status_code == 422


def test_rewrite_question_uses_llm_even_without_history(monkeypatch):
    from app.services import rag_service

    prompts = []

    def fake_complete(system, user, **kw):
        prompts.append(user)
        return '"İME kontenjanı kaç kişidir?"'

    monkeypatch.setattr(rag_service, "complete", fake_complete)
    assert rag_service.rewrite_question("kontenjan", []) == "İME kontenjanı kaç kişidir?"
    assert prompts == ["SON SORU: kontenjan"]


def test_rewrite_question_falls_back_on_empty_output(monkeypatch):
    from app.services import rag_service

    monkeypatch.setattr(rag_service, "complete", lambda *a, **kw: "  ")
    assert rag_service.rewrite_question("AGNO kaç?", []) == "AGNO kaç?"


def test_ui_files_are_revalidated():
    from fastapi.testclient import TestClient

    import app.main as main

    client = TestClient(main.app)
    r = client.get("/static/app.js")
    assert r.headers["cache-control"] == "no-cache"
    etag = r.headers["etag"]
    assert client.get("/static/app.js", headers={"If-None-Match": etag}).status_code == 304
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/health").headers


SUGGESTION = {"id": 7, "category": "Takvim", "question": "İME başvuru tarihi ne zaman?",
              "answer": "31 Aralık 2026", "sources": [], "ask_count": 3,
              "last_asked_at": None, "updated_at": None, "is_manual": False}


def test_groq_failure_suggests_similar_faq(client, monkeypatch):
    def boom(*a, **kw):
        raise _groq_error(groq.RateLimitError, 429)

    monkeypatch.setattr(chat, "generate_chat_response", boom)
    monkeypatch.setattr(chat, "suggest_faq", lambda db, vec: [SUGGESTION])
    r = client.post("/chat", json={"question": "başvuru ne zaman"})
    assert r.status_code == 503  # cevap verilmedi; öneriler cevap yerine geçmez
    body = r.json()
    assert body["suggestions"] == [SUGGESTION]
    assert "benzeyen" in body["detail"]
    assert not client.logged


def test_groq_connection_error_also_suggests(client, monkeypatch):
    def boom(*a, **kw):
        raise groq.APIConnectionError(request=httpx.Request("POST", "https://api.groq.com"))

    monkeypatch.setattr(chat, "generate_chat_response", boom)
    r = client.post("/chat", json={"question": "soru"})
    assert r.status_code == 503
    assert r.json()["suggestions"] == []
    assert "yanıt veremiyor" in r.json()["detail"]
    assert len(client.suggested_for) == 1


def test_follow_up_failing_to_condense_searches_last_question(client, monkeypatch):
    embedded = []

    def condense_fails(q, h):
        raise _groq_error(groq.RateLimitError, 429)

    monkeypatch.setattr(chat, "rewrite_question", condense_fails)
    monkeypatch.setattr(chat, "embed_query", lambda q: embedded.append(q) or [0.0] * 1024)
    history = [{"question": "Bilgisayar Müh. kontenjanı kaç?", "answer": "40"}]
    r = client.post("/chat", json={"question": "Peki Makine'de?", "history": history})
    assert r.status_code == 503
    assert embedded == ["Peki Makine'de?"]  # geçmiş birleştirilemedi; yalnızca son soru


def test_database_outage_returns_friendly_503(client, monkeypatch):
    from sqlalchemy.exc import OperationalError

    def db_down(*a, **kw):
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(chat, "generate_chat_response", db_down)
    r = client.post("/chat", json={"question": "soru"})
    assert r.status_code == 503
    assert r.json() == {"detail": "Sistem şu anda kullanılamıyor. Lütfen birkaç dakika sonra tekrar deneyin."}


def test_chat_rejects_second_question_while_first_is_answered(client, monkeypatch):
    """Aynı kullanıcının sorusu cevaplanırken gelen yeni soru 409 alır; başka
    kullanıcı etkilenmez; cevap bitince (hata olsa bile) yeniden sorulabilir."""
    inner = {}

    def answer(db, q, query_vec=None, **kw):
        same = client.post("/chat", json={"question": "ikinci"}, headers={"X-Client-Id": "a"})
        other = client.post("/chat", json={"question": "başka"}, headers={"X-Client-Id": "b"})
        inner["codes"] = (same.status_code, other.status_code)
        inner["detail"] = same.json()["detail"]
        return dict(ANSWER)

    monkeypatch.setattr(chat, "generate_chat_response", answer)
    first = client.post("/chat", json={"question": "birinci"}, headers={"X-Client-Id": "a"})
    assert first.status_code == 200
    assert inner["codes"][0] == 409 and "hâlâ cevaplanıyor" in inner["detail"]
    assert inner["codes"][1] != 409  # farklı kullanıcı engellenmez

    def boom(db, q, query_vec=None, **kw):
        raise RuntimeError("beklenmeyen")

    monkeypatch.setattr(chat, "generate_chat_response", boom)
    with pytest.raises(RuntimeError):
        client.post("/chat", json={"question": "soru"}, headers={"X-Client-Id": "a"})
    monkeypatch.setattr(chat, "generate_chat_response", lambda db, q, query_vec=None, **kw: dict(ANSWER))
    assert client.post("/chat", json={"question": "soru"}, headers={"X-Client-Id": "a"}).status_code == 200


def test_chat_owner_key_falls_back_to_ip():
    from starlette.requests import Request

    def req(headers):
        return Request({"type": "http", "headers": [(k.encode(), v.encode()) for k, v in headers],
                        "client": ("10.0.0.1", 1234)})

    assert chat.chat_owner_key(req([("x-client-id", "abc")])) == "id:abc"
    assert chat.chat_owner_key(req([])) == "ip:10.0.0.1"
    assert chat.chat_owner_key(req([("x-client-id", "x" * 65)])) == "ip:10.0.0.1"


FAQ_ITEM_ANSWER = {"answer": "AGNO'nuzun en az 2.50 olması gerekir. (İME Uygulama Yönergesi, Madde 11(2)-c)",
                   "sources": ["İME Uygulama Yönergesi, Madde 11(2)-c"], "templates": [],
                   "source_document_ids": [6], "linked_templates": [], "faq_id": 5, "from_faq": True}


def _no_generation(*a, **kw):
    raise AssertionError("SSS'de cevap varken yeni cevap üretilmemeli")


def test_exact_faq_question_is_answered_without_llm(client, monkeypatch):
    item = SimpleNamespace(id=5)
    monkeypatch.setattr(chat, "find_faq_answer", lambda db, q, vec, use_llm=True: None if use_llm else item)
    monkeypatch.setattr(chat, "faq_chat_response", lambda db, it, q: dict(FAQ_ITEM_ANSWER))
    monkeypatch.setattr(chat, "rewrite_question", _no_generation)
    monkeypatch.setattr(chat, "generate_chat_response", _no_generation)
    data = client.post("/chat", json={"question": "AGNO şartı nedir?"}).json()
    assert data["answer"].startswith("AGNO'nuzun en az 2.50") and data["from_faq"] is True
    assert "faq_id" not in data and "linked_templates" not in data  # yalnızca kayıt için
    assert client.logged[0][1]["faq_id"] == 5  # kayıt SSS başlığına bağlanır


def test_rewritten_question_matching_faq_skips_generation(client, monkeypatch):
    checks = []
    item = SimpleNamespace(id=5)

    def find(db, q, vec, use_llm=True):
        checks.append((q, use_llm))
        return item if use_llm else None

    monkeypatch.setattr(chat, "find_faq_answer", find)
    monkeypatch.setattr(chat, "faq_chat_response", lambda db, it, q: dict(FAQ_ITEM_ANSWER))
    monkeypatch.setattr(chat, "rewrite_question", lambda q, h: "İME için AGNO şartı nedir?")
    monkeypatch.setattr(chat, "generate_chat_response", _no_generation)
    data = client.post("/chat", json={"question": "agno sartı ne"}).json()
    assert data["from_faq"] is True
    assert checks == [("agno sartı ne", False), ("İME için AGNO şartı nedir?", True)]


def test_follow_up_and_multi_part_questions_are_not_matched_before_rewrite(client, monkeypatch):
    history = [{"question": "Bilgisayar Mühendisliği için İME kontenjanı kaç?", "answer": "40"}]
    client.post("/chat", json={"question": "Peki Makine'de?", "history": history})
    # Takip sorusu yazıldığı gibi aranmaz, yalnızca bağımsız hâliyle
    assert client.faq_checks == [("Makine Mühendisliği için İME kontenjanı kaç?", True)]

    client.faq_checks.clear()
    monkeypatch.setattr(chat, "rewrite_question", lambda q, h: "Devamsızlık kaç gün?\nSon başvuru ne zaman?")
    client.post("/chat", json={"question": "devamsızlık ve son başvuru"})
    assert client.faq_checks == [("devamsızlık ve son başvuru", False)]  # çok parçalı: SSS'de aranmaz

def test_personal_data_never_reaches_the_language_model(client, monkeypatch):
    """Soru ve önceki konuşma, dil modeline giden her adımdan önce gizlenir."""
    from app.services import rag_service

    sent = []
    monkeypatch.setattr(rag_service, "complete", lambda system, user, **kw: sent.append(user) or "  ")
    monkeypatch.setattr(chat, "rewrite_question", rag_service.rewrite_question)
    monkeypatch.setattr(chat, "generate_chat_response",
                        lambda db, q, query_vec=None, **kw: sent.append(q) or dict(ANSWER))
    private = ["201813709012", "ayse@ogr.balikesir.edu.tr", "0532 123 45 67"]
    question = f"No {private[0]}, mail {private[1]}, tel {private[2]}. Başvurum ne oldu?"
    history = [{"question": question, "answer": f"{private[1]} adresine yazılır."}]
    for body in ({"question": question}, {"question": question, "history": history}):
        assert client.post("/chat", json=body).status_code == 200
    assert len(sent) == 4
    seen = sent + [q for q, _ in client.faq_checks] + [args[0] for args in client.logged]
    assert not any(p in text for p in private for text in seen)
    assert all("Başvurum ne oldu?" in text for text in sent)
