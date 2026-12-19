"""Kişisel veri: günlüklere düşmemesi, bozulmuş adreslerin gizlenmesi, SSS onayı."""

import asyncio
import logging
import smtplib
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

import app.api.routes.admin_auth as admin_auth
import app.main as main
import app.services.admin_auth_service as auth
import app.services.faq_service as faq
import app.services.forward_service as forward
import app.services.nightly_service as nightly
from app.core.database import engine
from app.services.faq_service import mask_personal_data

ADDRESS = "gizli.ogrenci@ornek.invalid"


def _refuse(to, *args, **kwargs):
    raise smtplib.SMTPRecipientsRefused({to: (550, f"<{to}>: no such user".encode())})


def test_failed_email_does_not_log_address(monkeypatch, caplog):
    monkeypatch.setattr(forward, "send_email", _refuse)
    monkeypatch.setattr(auth, "send_email", _refuse)
    item = SimpleNamespace(id=1, email=ADDRESS, question="s", email_error=None)
    user = SimpleNamespace(email=ADDRESS, name="Test")
    with caplog.at_level(logging.DEBUG):
        forward.notify_student(item, "c")
        assert auth.send_link_email(user, "https://x/#sifre=abc", auth.PURPOSE_RESET) is False
    assert "gönderilemedi" in caplog.text and "550" in caplog.text
    assert "gizli.ogrenci" not in caplog.text
    assert "gizli.ogrenci" not in item.email_error and "550" in item.email_error
    assert item.email == ADDRESS  # yeniden denemek için kalır


def test_database_errors_hide_query_values():
    assert engine.hide_parameters is True
    db = create_engine("sqlite://", hide_parameters=engine.hide_parameters)
    with db.connect() as conn, pytest.raises(Exception) as err:
        conn.execute(text("select 1 from yok where e = :e"), {"e": ADDRESS})
    assert ADDRESS not in str(err.value)


@pytest.mark.parametrize("address", [
    "ali [at] x.com", "ali(at)x(nokta)com", "ali.can at balikesir.edu.tr", "ali @ x.com",
    "ali[et]ogr.balikesir.edu[nokta]tr", "ali (@) x.com",
])
def test_obfuscated_emails_are_masked(address):
    masked = mask_personal_data(f"Bana {address} adresinden yazın. Teşekkürler")
    assert masked == "Bana [gizlendi] adresinden yazın. Teşekkürler"


@pytest.mark.parametrize("sentence", [
    "Raporu sisteme at sonra haber ver.", "Maili at. Sonra ne olacak?",
    "Formu (et) imzalı mı vereceğim?", "AGNO 2.45 ile başvurabilir miyim?",
])
def test_ordinary_sentences_are_kept(sentence):
    assert mask_personal_data(sentence) == sentence


def test_new_faq_item_waits_for_approval(monkeypatch):
    result = {"answer": "c", "sources": ["Yönerge"], "templates": []}
    monkeypatch.setattr(faq, "canonicalize_question", lambda q, a: "Ali Veli başvurabilir mi?")
    monkeypatch.setattr(faq, "embed_query", lambda q: [0.0] * 1024)
    monkeypatch.setattr(faq, "_find_matching_faq", lambda *a: None)
    monkeypatch.setattr(faq, "answer_question", lambda *a: result)
    monkeypatch.setattr(faq, "is_publishable", lambda *a: True)
    monkeypatch.setattr(faq, "current_state", lambda db: (set(), set(), "x"))
    monkeypatch.setattr(faq, "_apply_answer", lambda item, r, fp: None)
    db = SimpleNamespace(add=lambda o: None, flush=lambda: None)
    item = faq._create_faq_item(db, SimpleNamespace(question="s", answer="c"), {"new_items": 0})
    assert item.is_approved is False and item.awaiting_approval is True


def test_search_text_is_not_written_to_access_log():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("1.2.3.4:5", "GET", "/admin/api/questions?search=Ali+Veli", "1.1", 200), None)
    access_log = logging.getLogger("uvicorn.access")
    assert all(f(record) if callable(f) else f.filter(record) for f in access_log.filters)
    assert record.getMessage() == '1.2.3.4:5 - "GET /admin/api/questions HTTP/1.1" 200'


def test_private_responses_are_not_cached():
    client = TestClient(main.app)
    assert client.get("/admin/api/auth/me").headers["cache-control"] == "no-store"
    assert client.post("/chat", json={}).headers["cache-control"] == "no-store"


def test_nightly_report_hides_groq_account_id(monkeypatch):
    def fail():
        raise RuntimeError("Rate limit reached in organization `org_01abcXYZ` on tokens per day")

    monkeypatch.setattr(nightly, "STEPS", [("sss", fail)])
    monkeypatch.setattr(nightly, "_save_run", lambda *a: None)
    monkeypatch.setattr(nightly, "send_alert_email", lambda report: False)
    detail = nightly._run_steps("elle")["sss"]
    assert "org_01abc" not in detail and "tokens per day" in detail


def test_forgot_password_sends_email_after_responding(monkeypatch):
    """Gönderim arka plan görevidir: cevap süresi hesabın varlığını ele vermez."""
    user = SimpleNamespace(id=1, email=ADDRESS, name="Test", is_active=True, password_hash="x")
    query = SimpleNamespace(filter=lambda *a: SimpleNamespace(first=lambda: user))
    monkeypatch.setattr(auth, "create_link_token", lambda *a: "tok")
    sent, tasks = [], BackgroundTasks()
    monkeypatch.setattr(auth, "send_link_email", lambda u, *a: sent.append(u.email))
    request = SimpleNamespace(client=SimpleNamespace(host="9.9.9.9"), base_url="http://testserver/")
    admin_auth.forgot_password(SimpleNamespace(email=ADDRESS), request,
                               SimpleNamespace(query=lambda *a: query), tasks)
    assert sent == [] and len(tasks.tasks) == 1
    asyncio.run(tasks())
    assert sent == [ADDRESS]
