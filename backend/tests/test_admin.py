"""Yönetici erişimi ve gece görevi raporlama testleri (ağ/veritabanı gerektirmez)."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.api.deps as deps
import app.api.routes.admin as admin
import app.main as main
import app.services.nightly_service as nightly
from app.core.rate_limit import SlidingWindowRateLimiter


@pytest.fixture
def client(monkeypatch):
    """Giriş yapmış yönetici olarak istemci (oturum kontrolü test_admin_auth.py'de)."""
    monkeypatch.setattr(deps, "failed_admin_logins", SlidingWindowRateLimiter([(600, 3)]))
    main.app.dependency_overrides[deps.require_admin] = lambda: SimpleNamespace(id=1, name="Test", email="t@x.edu.tr")
    yield TestClient(main.app)
    main.app.dependency_overrides.pop(deps.require_admin, None)


def test_admin_page_and_api_need_login():
    client = TestClient(main.app)
    # Sayfa girişsiz açılır (derlenmemişse 503 + açıklama), veriler oturum ister
    assert client.get("/admin").status_code in (200, 503)
    # Başka sitelerden gelen istekler (CSRF) özel başlığı ekleyemez: reddedilir
    assert client.get("/admin/api/summary").status_code == 403
    r = client.get("/admin/api/summary", headers={"X-Requested-With": "ime-admin"})
    assert r.status_code == 401
    # Eski ortak anahtar artık geçmez
    r = client.get("/admin/api/summary", headers={"X-Requested-With": "ime-admin", "Authorization": "Bearer x"})
    assert r.status_code == 401


def test_admin_nightly_conflict(client, monkeypatch):
    monkeypatch.setattr(nightly, "_run_lock", nightly.threading.Lock())
    nightly._run_lock.acquire()  # görev çalışıyormuş gibi
    try:
        r = client.post("/admin/api/nightly/run")
        assert r.status_code == 409  # kimlik doğrulandı, görev zaten çalışıyor
    finally:
        nightly._run_lock.release()


def test_report_has_error():
    assert not nightly.report_has_error({"yonerge": "değişmedi", "sss": {"new_items": 0}})
    assert nightly.report_has_error({"yonerge": "hata: ConnectError: ..."})
    assert nightly.report_has_error({"takvim_ve_sablonlar": {"takvim": "hata: bulunamadı"}})


def test_run_nightly_prevents_concurrent_runs(monkeypatch):
    monkeypatch.setattr(nightly, "_run_lock", nightly.threading.Lock())
    nightly._run_lock.acquire()
    try:
        with pytest.raises(nightly.NightlyAlreadyRunning):
            nightly.run_nightly()
    finally:
        nightly._run_lock.release()


def test_run_nightly_saves_report_and_alerts_on_error(monkeypatch):
    saved, alerts = [], []
    monkeypatch.setattr(nightly, "STEPS", [
        ("yonerge", lambda: "değişmedi"),
        ("takvim_ve_sablonlar", lambda: (_ for _ in ()).throw(ConnectionError("site kapalı"))),
        ("sss", lambda: {"new_items": 0}),
    ])
    monkeypatch.setattr(nightly, "_save_run", lambda *a: saved.append(a))
    monkeypatch.setattr(nightly, "send_alert_email", lambda report: alerts.append(report))

    report = nightly.run_nightly(trigger="elle")

    assert report["yonerge"] == "değişmedi"
    assert report["takvim_ve_sablonlar"].startswith("hata: ConnectionError")
    assert report["sss"] == {"new_items": 0}  # önceki adımın hatası sonrakini durdurmaz
    assert saved and saved[0][0] == "elle" and saved[0][3] is True
    assert alerts == [report]


def test_send_alert_email(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            sent.append(("starttls",))

        def login(self, user, password):
            sent.append(("login", user))

        def send_message(self, msg):
            sent.append(("send", msg["To"], msg["Subject"], msg.get_content()))

    import app.core.mailer as mailer

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert nightly.send_alert_email({"x": "hata"}) is False  # ayar yoksa gönderilmez

    monkeypatch.setenv("SMTP_HOST", "smtp.ornek.edu.tr")
    monkeypatch.setenv("SMTP_USER", "bot@ornek.edu.tr")
    monkeypatch.setenv("ALERT_EMAIL_TO", "komisyon@ornek.edu.tr")
    assert nightly.send_alert_email({"yonerge": "hata: ConnectError"}) is True
    assert ("connect", "smtp.ornek.edu.tr", 587) in sent
    assert ("starttls",) in sent and ("login", "bot@ornek.edu.tr") in sent
    send = [s for s in sent if s[0] == "send"][0]
    assert send[1] == "komisyon@ornek.edu.tr" and "hata: ConnectError" in send[3]


def test_faq_update_rejects_empty_answer(client, monkeypatch):
    ok = {}
    r = client.patch("/admin/api/faq/1", json={"answer": ""}, headers=ok)
    assert r.status_code == 422
    r = client.patch("/admin/api/faq/1", json={"answer": "x" * 4001}, headers=ok)
    assert r.status_code == 422


def test_questions_rejects_unknown_status(client, monkeypatch):
    r = client.get(
        "/admin/api/questions?status=hepsi"
    )
    assert r.status_code == 422


class _FakeSession:
    """update_question_faq için yeterli kadar Session taklidi."""

    def __init__(self, logs):
        self.logs = logs
        self.commits = 0
        self.added = []

    def get(self, _model, key):
        return self.logs.get(key)

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1


@pytest.fixture
def question_faq(client, monkeypatch):
    """Soru üzerinden SSS ucu: başlık açma ve yanıt dönüşü taklit edilir."""
    from types import SimpleNamespace

    from app.core.database import get_db

    item = SimpleNamespace(id=7, answer="Bot cevabı", is_approved=False, is_manual=False)
    logs = {
        1: SimpleNamespace(id=1, faq_id=None, question="s1"),  # cevaplanamamış, başlığı yok
        2: SimpleNamespace(id=2, faq_id=7, question="s2"),  # zaten başlığa bağlı
    }
    db = _FakeSession(logs)
    created = []

    def fake_faq_for_log(_db, log):
        if log.faq_id is None:
            created.append(log.id)
            log.faq_id = item.id
        return item

    def fake_manual(_db, it, answer):
        it.answer, it.is_manual = answer, True

    monkeypatch.setattr(admin, "faq_for_log", fake_faq_for_log)
    monkeypatch.setattr(admin, "set_manual_answer", fake_manual)
    monkeypatch.setattr(admin, "_faq_response", lambda _db, it: {
        "id": it.id, "answer": it.answer, "is_approved": it.is_approved, "is_manual": it.is_manual,
    })
    main.app.dependency_overrides[get_db] = lambda: db
    yield SimpleNamespace(item=item, created=created, db=db,
                          headers={})
    main.app.dependency_overrides.pop(get_db, None)


def test_question_answer_opens_visible_faq(client, question_faq):
    r = client.post("/admin/api/questions/1/faq", json={"answer": " Yönetici cevabı "},
                    headers=question_faq.headers)
    assert r.status_code == 200
    # Başlığı olmayan sorudan başlık açıldı; yönetici cevap yazdığı için görünür
    assert question_faq.created == [1]
    assert r.json() == {"id": 7, "answer": "Yönetici cevabı", "is_approved": True, "is_manual": True}
    assert question_faq.db.commits == 1


def test_question_hide_keeps_existing_faq(client, question_faq):
    question_faq.item.is_approved = True
    r = client.post("/admin/api/questions/2/faq", json={"is_approved": False},
                    headers=question_faq.headers)
    assert r.status_code == 200 and r.json()["is_approved"] is False
    assert question_faq.item.awaiting_approval is False  # yönetici kararını verdi
    assert question_faq.created == []  # var olan başlık kullanıldı


def test_question_faq_errors(client, question_faq):
    h = question_faq.headers
    assert client.post("/admin/api/questions/99/faq", json={"is_approved": False}, headers=h).status_code == 404
    assert client.post("/admin/api/questions/1/faq", json={"answer": "   "}, headers=h).status_code == 422
    assert question_faq.created == []  # hatalı istekte başlık açılmaz


def test_question_edit_changes_faq_title(client, question_faq, monkeypatch):
    edited = []
    monkeypatch.setattr(admin, "set_question", lambda it, q: edited.append((it.id, q)))
    h = question_faq.headers
    assert client.post("/admin/api/questions/2/faq", json={"question": "  "}, headers=h).status_code == 422
    assert client.post("/admin/api/questions/1/faq", json={"question": ""}, headers=h).status_code == 422
    assert question_faq.created == [] and edited == []

    r = client.post("/admin/api/questions/2/faq", json={"question": " İME nedir? "}, headers=h)
    assert r.status_code == 200 and edited == [(7, "İME nedir?")]
    assert r.json()["answer"] == "Bot cevabı"  # cevaba dokunulmaz


def test_delete_question_endpoint(client, question_faq, monkeypatch):
    deleted = []

    def fake_delete(_db, log):
        deleted.append(log.id)
        return question_faq.item if log.id == 2 else None

    monkeypatch.setattr(admin, "delete_question_log", fake_delete)
    monkeypatch.setattr(admin.report_service, "delete_question_copies", lambda _db, q: (2, 1))
    h = question_faq.headers
    assert client.delete("/admin/api/questions/99", headers=h).status_code == 404
    r = client.delete("/admin/api/questions/1", headers=h)
    assert r.status_code == 200 and r.json() == {"faq": None, "copies_deleted": 2, "pending_copies": 1}
    r = client.delete("/admin/api/questions/2", headers=h)
    assert r.json()["faq"]["id"] == 7  # başlık kaldı (başka sorular bağlı)
    assert deleted == [1, 2] and question_faq.db.commits == 2


def test_send_email_uses_ssl_on_port_465(monkeypatch):
    import app.core.mailer as mailer

    calls = []

    class Fake:
        def __init__(self, host, port, timeout):
            calls.append((type(self).__name__, host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            calls.append(("starttls",))

        def login(self, user, password):
            calls.append(("login", user))

        def send_message(self, msg):
            calls.append(("send", msg["To"]))

    class SSL(Fake):
        pass

    monkeypatch.setattr(mailer.smtplib, "SMTP", Fake)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", SSL)
    monkeypatch.setenv("SMTP_HOST", "mail.isletme.com.tr")
    monkeypatch.setenv("SMTP_USER", "ime@isletme.com.tr")
    monkeypatch.setenv("SMTP_PORT", "465")
    mailer.send_email("ogrenci@ornek.edu.tr", "Konu", "Metin")
    # 465: baştan SSL, ayrıca STARTTLS yapılmaz
    assert calls == [("SSL", "mail.isletme.com.tr", 465), ("login", "ime@isletme.com.tr"),
                     ("send", "ogrenci@ornek.edu.tr")]


def _capture_sent_message(monkeypatch):
    import app.core.mailer as mailer

    sent = []

    class Fake:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr(mailer.smtplib, "SMTP", Fake)
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_FROM", "İME Asistanı <ime.asistani@gmail.com>")
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_NO_REPLY_TO", raising=False)
    return mailer, sent


def test_no_reply_email_cannot_be_answered(monkeypatch):
    mailer, sent = _capture_sent_message(monkeypatch)
    mailer.send_email("ogrenci@gmail.com", "Konu", "Metin", no_reply=True)
    msg = sent[0]
    # Gönderen adres aynı (Gmail başka adresle göndermez), yanıt no-reply adresine gider
    assert "ime.asistani@gmail.com" in msg["From"] and "yanıtlamayınız" in str(msg["From"])
    assert "no-reply@ime-asistani.invalid" in msg["Reply-To"]
    assert msg["Auto-Submitted"] == "auto-generated" and msg["X-Auto-Response-Suppress"] == "All"
    assert msg["Message-ID"]

    monkeypatch.setenv("SMTP_NO_REPLY_TO", "noreply@balikesir.edu.tr")
    mailer.send_email("ogrenci@gmail.com", "Konu", "Metin", no_reply=True)
    assert "noreply@balikesir.edu.tr" in sent[1]["Reply-To"]


def test_regular_email_keeps_reply_to_sender(monkeypatch):
    mailer, sent = _capture_sent_message(monkeypatch)
    mailer.send_email("danisman@balikesir.edu.tr", "Konu", "Metin")
    assert sent[0]["Reply-To"] is None and sent[0]["Auto-Submitted"] is None
