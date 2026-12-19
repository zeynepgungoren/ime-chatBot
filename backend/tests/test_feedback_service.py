"""Geri bildirim bildirimlerinin testleri (veritabanı/SMTP gerektirmez)."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import app.api.deps as deps
import app.api.routes.admin as admin
import app.main as main
import app.services.feedback_service as fb
from app.core.database import get_db

IST = ZoneInfo("Europe/Istanbul")
MORNING = datetime(2026, 12, 14, 9, 0, tzinfo=IST)
NIGHT = datetime(2026, 12, 13, 22, 30, tzinfo=IST)


def _item(**kw):
    base = dict(id=1, rating="hata", reason="yanlis", comment="Tarih yanlış", question="Başvuru ne zaman?",
                answer="15 Ocak.", created_at=datetime(2026, 12, 18, 10, 0), read_at=None, notified_at=None)
    return SimpleNamespace(**{**base, **kw})


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *a):
        return self

    def order_by(self, *a):
        return self

    def all(self):
        return [r for r in self.rows if r.notified_at is None]


class _Db:
    def __init__(self, rows):
        self.rows, self.commits = rows, 0

    def query(self, *a):
        return _Query(self.rows)

    def commit(self):
        self.commits += 1

    def close(self):
        pass


def _setup(monkeypatch, rows):
    db = _Db(rows)
    monkeypatch.setattr(fb, "SessionLocal", lambda: db)
    sent = []
    monkeypatch.setattr(fb, "send_email", lambda to, subject, body, **kw: sent.append((to, subject, body)))
    monkeypatch.setenv("ALERT_EMAIL_TO", "danisman@balikesir.edu.tr")
    return db, sent


def test_feedback_email_contains_reported_answer():
    subject, body = fb.feedback_email([_item()], "https://ime.example/admin")
    assert subject == "İME Asistanı: yeni hata bildirimi"
    assert "18.12.2026 13:00" in body  # UTC 10:00 -> Türkiye saati
    assert "Bir öğrenci" in body
    for text in ("Neden: Bilgi yanlış", "Öğrencinin açıklaması: Tarih yanlış", "Soru: Başvuru ne zaman?",
                 "Botun cevabı:\n15 Ocak.", "https://ime.example/admin"):
        assert text in body

    subject, body = fb.feedback_email(
        [_item(), _item(id=2), _item(id=3, rating="genel", comment="Çok faydalı", reason=None)], None
    )
    assert subject == "İME Asistanı: yeni 2 hata bildirimi ve geri bildirim"
    assert "1. Hata bildirimi" in body and "3. Genel geri bildirim" in body and "Çok faydalı" in body


def test_feedback_notified_only_in_working_hours(monkeypatch):
    first, second = _item(id=1), _item(id=2, rating="genel", reason=None, comment="Teşekkürler")
    db, sent = _setup(monkeypatch, [first, second])

    assert fb.notify_feedback_pending(now=NIGHT) == 0  # gece: sabah toplu gider
    assert sent == [] and first.notified_at is None

    assert fb.notify_feedback_pending("https://ime.example/admin", now=MORNING) == 2
    (to, subject, _body), = sent
    assert to == "danisman@balikesir.edu.tr" and "hata bildirimi ve geri bildirim" in subject
    assert first.notified_at and second.notified_at and db.commits == 1

    assert fb.notify_feedback_pending(now=MORNING) == 0  # ikinci kez gönderilmez
    assert len(sent) == 1


def test_feedback_not_marked_when_email_fails(monkeypatch):
    item = _item()
    _setup(monkeypatch, [item])

    def fail(*a, **kw):
        raise OSError("SMTP kapalı")

    monkeypatch.setattr(fb, "send_email", fail)
    assert fb.notify_feedback_pending(now=MORNING) == 0
    assert item.notified_at is None  # sonraki kontrolde yeniden denenir


# ------------------------------------------------------------------ yönetici uçları


@pytest.fixture
def admin_client(monkeypatch):
    main.app.dependency_overrides[deps.require_admin] = lambda: SimpleNamespace(id=1, name="Test")
    rows = {1: _item(id=1), 2: _item(id=2, rating="iyi")}  # 2: eski beğeni oyu, gösterilmez

    class Db:
        deleted, commits = [], 0

        def get(self, _model, key):
            return rows.get(key)

        def delete(self, obj):
            self.deleted.append(obj)

        def add(self, _obj):  # işlem kaydı
            pass

        def commit(self):
            Db.commits += 1

    db = Db()
    main.app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(admin.feedback_service, "list_feedback", lambda _db, unread, limit: [rows[1]])
    c = TestClient(main.app)
    c.rows, c.db = rows, db
    yield c
    main.app.dependency_overrides.clear()


def test_admin_feedback_list_read_and_delete(admin_client):
    data = admin_client.get("/admin/api/feedback").json()
    assert data[0]["id"] == 1 and data[0]["reason_label"] == "Bilgi yanlış" and data[0]["answer"] == "15 Ocak."

    r = admin_client.post("/admin/api/feedback/1/read")
    assert r.status_code == 200 and r.json()["read_at"] and admin_client.rows[1].read_at
    admin_client.post("/admin/api/feedback/1/read?read=false")
    assert admin_client.rows[1].read_at is None

    assert admin_client.post("/admin/api/feedback/2/read").status_code == 404  # eski oy
    assert admin_client.delete("/admin/api/feedback/9").status_code == 404
    assert admin_client.delete("/admin/api/feedback/1").status_code == 200
    assert admin_client.db.deleted == [admin_client.rows[1]]
