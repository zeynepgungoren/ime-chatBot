"""Öğrenci geri bildirimi (/chat/feedback) ve şablon listesi (/templates)."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.api.routes.feedback as feedback
import app.main as main
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows

    def order_by(self, *a):
        return self

    def all(self):
        return self.rows


class FakeSession:
    def __init__(self, templates=()):
        self.added = []
        self.committed = False
        self.templates = list(templates)

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.committed = True

    def query(self, *a):
        return FakeQuery(self.templates)


@pytest.fixture
def session(monkeypatch):
    db = FakeSession(
        [SimpleNamespace(name="İME Başvuru Formu", file_path="https://x/form.docx", file_format="DOCX")]
    )
    main.app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(feedback, "feedback_rate_limiter", SlidingWindowRateLimiter([(3600, 2)]))
    # Bildirim gerçek veritabanına/SMTP'ye gitmesin; çağrıldığı kaydedilir
    db.notified = []
    monkeypatch.setattr(feedback, "notify_feedback_pending", lambda url: db.notified.append(url))
    yield db
    main.app.dependency_overrides.clear()


@pytest.fixture
def client(session):
    return TestClient(main.app)


def test_error_report_is_stored_masked_and_notified(client, session):
    res = client.post(
        "/chat/feedback",
        json={
            "rating": "hata",
            "reason": "eksik",
            "comment": "Bana ali@ornek.com adresinden yazın",
            "question": "Devamsızlık kaç gün?",
            "answer": "5 gün.",
        },
    )
    assert res.status_code == 201
    assert session.committed
    row = session.added[0]
    assert row.rating == "hata" and row.reason == "eksik"
    assert row.question == "Devamsızlık kaç gün?" and row.answer == "5 gün."
    assert "ali@ornek.com" not in row.comment
    # Kayıttan sonra yöneticiye e-posta bildirimi denenir (saat dışındaysa sonra gider)
    assert session.notified == ["http://testserver/admin"]


def test_reason_is_dropped_for_general_feedback(client, session):
    res = client.post("/chat/feedback", json={"rating": "genel", "reason": "yanlis", "comment": "Güzel"})
    assert res.status_code == 201
    assert session.added[0].reason is None and session.notified


def test_general_feedback_needs_text(client, session):
    assert client.post("/chat/feedback", json={"rating": "genel", "comment": "  "}).status_code == 422
    assert not session.added and not session.notified


@pytest.mark.parametrize("rating", ["harika", "iyi", "kotu"])  # beğen/beğenme kaldırıldı
def test_unknown_rating_is_rejected(client, rating):
    assert client.post("/chat/feedback", json={"rating": rating}).status_code == 422


def test_feedback_rate_limit(client):
    for _ in range(2):
        assert client.post("/chat/feedback", json={"rating": "hata"}).status_code == 201
    assert client.post("/chat/feedback", json={"rating": "hata"}).status_code == 429


def test_templates_list(client):
    assert client.get("/templates").json() == [
        {"name": "İME Başvuru Formu", "file_path": "https://x/form.docx", "file_format": "DOCX"}
    ]
