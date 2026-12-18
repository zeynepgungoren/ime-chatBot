"""Cevaplanamayan sorunun İME Komisyonu'na iletilmesi (ağ/veritabanı gerektirmez)."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import app.api.deps as deps
import app.api.routes.admin as admin
import app.api.routes.chat as chat
import app.api.routes.forward as forward_routes
import app.main as main
import app.services.forward_service as fw
from app.core.database import get_db
from app.core.mailer import EmailNotConfigured
from app.core.rate_limit import SlidingWindowRateLimiter
from app.services.faq_service import categorize
from app.services.rag_service import is_no_answer

NO_ANSWER = (
    "Bu konuda İME yönergesinde açık bir hüküm bulunmamaktadır. Detaylı bilgi ve "
    "değerlendirme için Bilgisayar Mühendisliği İME Komisyonu ile iletişime geçmelisiniz."
)


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *a):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None

    def order_by(self, *a):
        return self


class FakeSession:
    def __init__(self, items=None, logs=None):
        self.items = items or {}
        self.logs = logs or []  # answer_forward'ın bağlayacağı soru kayıtları
        self.added, self.commits = [], 0

    def query(self, *a):
        return _Query(self.logs)

    def get(self, _model, key):
        return self.items.get(key)

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        for i, obj in enumerate(self.added, start=100):
            if getattr(obj, "id", None) is None:
                obj.id = i

    def commit(self):
        self.commits += 1

    def close(self):
        pass


# ------------------------------------------------------------------ anahtar


def test_forward_token_binds_question_and_secret(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "anahtar")
    token = fw.forward_token("Soru?")
    assert token and fw.verify_forward_token("Soru?", token)
    assert not fw.verify_forward_token("Başka soru?", token)  # başka metin iletilemez
    assert not fw.verify_forward_token("Soru?", "x")
    monkeypatch.setenv("SECRET_KEY", "yeni-anahtar")
    assert not fw.verify_forward_token("Soru?", token)

    # SECRET_KEY yoksa sunucu açılışında üretilen rastgele anahtar kullanılır
    monkeypatch.delenv("SECRET_KEY")
    token = fw.forward_token("Soru?")
    assert fw.verify_forward_token("Soru?", token)


def test_is_valid_email():
    assert fw.is_valid_email("ogrenci@ogr.balikesir.edu.tr")
    for bad in ("", "ogrenci", "ogrenci@", "@balikesir.edu.tr", "a b@c.com", "a@b", "a@b.c"):
        assert not fw.is_valid_email(bad), bad


def test_is_no_answer_and_category():
    assert is_no_answer(NO_ANSWER, [])
    assert not is_no_answer(NO_ANSWER, ["İME Uygulama Yönergesi, Madde 9"])
    assert not is_no_answer("AGNO en az 2.50 olmalıdır.", [])
    assert categorize("Yaz okulunda İME yapılabilir mi?") == "Diğer"


# ---------------------------------------------------------------- /chat akışı


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "anahtar")
    monkeypatch.setattr(chat, "embed_query", lambda q: [0.0] * 1024)
    monkeypatch.setattr(chat, "log_question", lambda *a, **kw: None)
    monkeypatch.setattr(chat, "rewrite_question", lambda q, h: q)
    monkeypatch.setattr(chat, "find_faq_answer", lambda *a, **kw: None)  # SSS'de eşleşme yok
    monkeypatch.setattr(chat, "chat_rate_limiter", SlidingWindowRateLimiter([(60, 100)]))
    monkeypatch.setattr(forward_routes, "forward_rate_limiter", SlidingWindowRateLimiter([(60, 100)]))
    # Danışman bildirimi gerçek veritabanına/SMTP'ye gitmesin
    monkeypatch.setattr(forward_routes, "notify_advisor_pending", lambda *a: 0)
    monkeypatch.setattr(deps, "failed_admin_logins", SlidingWindowRateLimiter([(600, 100)]))
    db = FakeSession()
    main.app.dependency_overrides[get_db] = lambda: db
    # Yönetici uçları giriş yapmış yönetici olarak çağrılır (oturum: test_admin_auth.py)
    main.app.dependency_overrides[deps.require_admin] = lambda: SimpleNamespace(id=1, name="Test")
    c = TestClient(main.app)
    c.db = db
    yield c
    main.app.dependency_overrides.clear()


def _answer(monkeypatch, answer, sources):
    monkeypatch.setattr(chat, "generate_chat_response", lambda db, q, query_vec=None, **kw: {
        "answer": answer, "sources": sources, "templates": []})


def test_chat_offers_forward_only_when_bot_cannot_answer(client, monkeypatch):
    _answer(monkeypatch, NO_ANSWER, [])
    data = client.post("/chat", json={"question": "Yaz okulunda İME yapabilir miyim?"}).json()
    assert data["forward"]["question"] == "Yaz okulunda İME yapabilir miyim?"
    assert fw.verify_forward_token(data["forward"]["question"], data["forward"]["token"])

    _answer(monkeypatch, "AGNO en az 2.50 olmalıdır.", ["İME Uygulama Yönergesi, Madde 11(2)"])
    assert "forward" not in client.post("/chat", json={"question": "AGNO?"}).json()


def test_forward_endpoint_validates_and_saves(client, monkeypatch):
    saved = []

    def fake_create(db, q, email):
        saved.append((q, email))
        return SimpleNamespace(id=7, advisor_notified_at=None)

    monkeypatch.setattr(forward_routes, "create_forward", fake_create)
    notified = []
    monkeypatch.setattr(forward_routes, "notify_advisor_pending", lambda url: notified.append(url))
    question = "Yaz okulunda İME yapabilir miyim?"
    token = fw.forward_token(question)

    def post(**overrides):
        body = {"question": question, "token": token}
        return client.post("/chat/forward", json={**body, **overrides})

    assert post(email="gecersiz").status_code == 422
    assert post(token="sahte").status_code == 400
    assert post(question="Başka bir metin").status_code == 400  # imza bu metne ait değil
    assert saved == []

    r = post()  # e-posta istenmeden iletilir
    assert r.status_code == 201 and "iletildi" in r.json()["detail"]
    assert r.json()["id"] == 7
    # E-postasız: cevap yalnızca SSS'de yayımlanabilir; kişisel cevap için e-posta gerekir
    assert "e-posta adresinize" not in r.json()["detail"]
    assert "Sıkça Sorulan Sorular'da yayımlanacak" in r.json()["detail"]
    assert post(email="  ").status_code == 201  # boş e-posta = e-postasız
    r = post(email="  ogrenci@ogr.balikesir.edu.tr ")
    assert r.status_code == 201 and "e-posta adresinize" in r.json()["detail"]
    assert "yayımlanabilir" in r.json()["detail"]  # SSS'de yayımlanması kesin değil
    assert saved == [(question, None), (question, None), (question, "ogrenci@ogr.balikesir.edu.tr")]
    assert client.db.commits == 3
    # Her iletmeden sonra bekleyen bildirimler denenir (saat dışındaysa gönderilmez)
    assert notified == ["http://testserver/admin"] * 3

    # Aynı soru zaten bekliyorsa yeni kayıt danışmana ayrıca bildirilmiş sayılır
    created = []
    monkeypatch.setattr(forward_routes, "create_forward", lambda db, q, email: created.append(
        SimpleNamespace(id=8, advisor_notified_at=None)) or created[-1])
    client.db.logs = [_pending(id=7)]
    assert post().status_code == 201 and created[0].advisor_notified_at is not None


def _notify_setup(monkeypatch, items):
    db = FakeSession(logs=items)
    monkeypatch.setattr(fw, "SessionLocal", lambda: db)
    sent = []
    monkeypatch.setattr(fw, "send_email", lambda to, subject, body, **kw: sent.append((to, subject, body)))
    monkeypatch.setenv("ALERT_EMAIL_TO", "danisman@balikesir.edu.tr")
    return db, sent


IST = ZoneInfo("Europe/Istanbul")
MORNING = datetime(2026, 12, 14, 8, 0, tzinfo=IST)
NIGHT = datetime(2026, 12, 13, 22, 30, tzinfo=IST)


def test_notify_hours(monkeypatch):
    # .env'deki saatlerden bağımsız: 08:00-17:00
    monkeypatch.setattr(fw.config, "ADVISOR_NOTIFY_START_HOUR", 8)
    monkeypatch.setattr(fw.config, "ADVISOR_NOTIFY_END_HOUR", 17)
    assert fw.in_notify_hours(MORNING)
    assert fw.in_notify_hours(datetime(2026, 12, 14, 16, 59, tzinfo=IST))
    assert not fw.in_notify_hours(datetime(2026, 12, 14, 17, 0, tzinfo=IST))
    assert not fw.in_notify_hours(datetime(2026, 12, 14, 7, 59, tzinfo=IST))
    assert not fw.in_notify_hours(NIGHT)


def test_advisor_notified_only_in_working_hours(monkeypatch):
    first = _pending(id=1, question="Yaz okulunda İME olur mu?")
    second = _pending(id=2, question="İME uzaktan yapılabilir mi?")
    for item in (first, second):
        item.advisor_notified_at = None
    db, sent = _notify_setup(monkeypatch, [first, second])

    # Gece: gönderilmez, sorular bildirim bekler
    assert fw.notify_advisor_pending("https://ime.example/admin", now=NIGHT) == 0
    assert sent == [] and first.advisor_notified_at is None

    # Sabah 08:00: hepsi tek e-postada
    assert fw.notify_advisor_pending("https://ime.example/admin", now=MORNING) == 2
    (to, subject, body), = sent
    assert to == "danisman@balikesir.edu.tr" and "2 yeni soru" in subject
    assert "1. Yaz okulunda İME olur mu?" in body and "2. İME uzaktan yapılabilir mi?" in body
    assert "https://ime.example/admin" in body
    assert first.advisor_notified_at and second.advisor_notified_at and db.commits == 1


def test_advisor_notification_retried_when_sending_fails(monkeypatch):
    item = _pending(id=1)
    item.advisor_notified_at = None
    db, sent = _notify_setup(monkeypatch, [item])

    def broken(*a, **kw):
        raise OSError("bağlantı yok")

    monkeypatch.setattr(fw, "send_email", broken)
    assert fw.notify_advisor_pending(now=MORNING) == 0  # hata yutulur, iletme bozulmaz
    assert item.advisor_notified_at is None and db.commits == 0  # sonra yeniden denenir

    monkeypatch.delenv("ALERT_EMAIL_TO")
    assert fw.notify_advisor_pending(now=MORNING) == 0  # adres yoksa gönderilmez


def test_answer_without_email_publishes_silently(monkeypatch):
    monkeypatch.setattr(fw, "embed_query", lambda q: [0.1] * 1024)
    monkeypatch.setattr(fw, "send_email", lambda *a, **kw: pytest.fail("e-posta gönderilmemeli"))
    item = _pending(email=None)
    fw.answer_forward(FakeSession(), item, "Soru?", "Cevap.")
    assert item.status == fw.STATUS_ANSWERED and item.email_error is None


def test_forward_endpoint_rate_limit(client, monkeypatch):
    monkeypatch.setattr(forward_routes, "create_forward", lambda *a: SimpleNamespace(id=1, advisor_notified_at=None))
    monkeypatch.setattr(forward_routes, "forward_rate_limiter", SlidingWindowRateLimiter([(3600, 2)]))
    token = fw.forward_token("Soru?")
    body = {"question": "Soru?", "token": token, "email": "a@ornek.edu.tr"}
    codes = [client.post("/chat/forward", json=body).status_code for _ in range(3)]
    assert codes == [201, 201, 429]


# ------------------------------------------------------- cevaplama ve e-posta


def _pending(**kw):
    base = dict(id=1, question="Yaz okulunda İME yapabilir miyim?", email="a@ornek.edu.tr",
                status=fw.STATUS_PENDING, created_at=datetime(2026, 12, 1), answered_at=None,
                email_sent_at=None, email_error=None, faq_id=None, faq_item=None,
                answer=None, answer_channel=None, advisor_notified_at=None)
    return SimpleNamespace(**{**base, **kw})


def test_answer_forward_publishes_faq_and_emails_student(monkeypatch):
    sent = []
    monkeypatch.setattr(fw, "embed_query", lambda q: [0.1] * 1024)
    monkeypatch.setattr(fw, "send_email",
                        lambda to, subject, body, **kw: sent.append((to, subject, body, kw)))
    db, item = FakeSession(), _pending()

    faq = fw.answer_forward(db, item, "Yaz okulunda İME yapılabilir mi?", "Hayır, yapılamaz.")

    assert (faq.category, faq.is_manual, faq.is_approved) == ("Diğer", True, True)
    assert faq.reference_article == "İME Komisyonu cevabı"
    assert faq.question == "Yaz okulunda İME yapılabilir mi?"
    assert item.status == fw.STATUS_ANSWERED and item.faq_id == faq.id
    assert sent[0][0] == "a@ornek.edu.tr" and "Hayır, yapılamaz." in sent[0][2]
    assert sent[0][3] == {"no_reply": True}  # öğrenci cevabı yanıtlayamaz
    assert item.email is None and item.email_sent_at is not None  # adres gönderimden sonra silinir


def test_answer_forward_links_student_question_logs(monkeypatch):
    monkeypatch.setattr(fw, "embed_query", lambda q: [0.1] * 1024)
    monkeypatch.setattr(fw, "send_email", lambda *a, **kw: None)
    logs = [SimpleNamespace(id=i, faq_id=None, is_answered=False, clustered_at=None) for i in (11, 12)]
    item = _pending(email=None)
    faq = fw.answer_forward(FakeSession(logs=logs), item, "Yaz okulunda İME yapılabilir mi?", "Hayır.")
    # Soru-Cevap Kayıtları'nda artık cevaplanmış ve SSS başlığına bağlı görünür
    assert all(l.faq_id == faq.id and l.is_answered and l.clustered_at for l in logs)
    assert faq.ask_count == 2


def test_answer_forward_cleans_unedited_student_question(monkeypatch):
    monkeypatch.setattr(fw, "embed_query", lambda q: [0.1] * 1024)
    monkeypatch.setattr(fw, "send_email", lambda *a, **kw: None)
    monkeypatch.setattr(fw, "canonicalize_question", lambda q, a: "İME maaşını okul mu öder?")
    item = _pending(question="maaşı okul mu ödüyor")
    faq = fw.answer_forward(FakeSession(), item, "maaşı okul mu ödüyor", "Hayır.")
    assert faq.question == "İME maaşını okul mu öder?" and faq.category == "Diğer"

    def down(q, a):
        raise RuntimeError("Groq yok")

    monkeypatch.setattr(fw, "canonicalize_question", down)  # dil modeli yoksa olduğu gibi
    item = _pending(question="maaşı okul mu ödüyor")
    assert fw.answer_forward(FakeSession(), item, "maaşı okul mu ödüyor", "Hayır.").question == (
        "maaşı okul mu ödüyor")


def test_answer_forward_keeps_email_when_sending_fails(monkeypatch):
    monkeypatch.setattr(fw, "embed_query", lambda q: [0.1] * 1024)

    def not_configured(*a, **kw):
        raise EmailNotConfigured("yok")

    monkeypatch.setattr(fw, "send_email", not_configured)
    item = _pending()
    fw.answer_forward(FakeSession(), item, "Soru?", "Cevap.")
    assert item.status == fw.STATUS_ANSWERED  # cevap yine de yayımlanır
    assert item.email == "a@ornek.edu.tr" and "SMTP" in item.email_error  # yeniden denenebilir

    def broken(*a, **kw):
        raise ConnectionError("bağlantı yok")

    monkeypatch.setattr(fw, "send_email", broken)
    fw.notify_student(item, "Cevap.")
    assert "bağlantı yok" in item.email_error and item.email_sent_at is None


def test_close_forward_deletes_email():
    item = _pending()
    fw.close_forward(item)
    assert item.status == fw.STATUS_CLOSED and item.email is None


# ------------------------------------------------------------------ yönetici


def test_admin_answer_and_close_endpoints(client, monkeypatch):
    h = {"Authorization": "Bearer anahtar"}
    pending, done = _pending(id=1), _pending(id=2, status=fw.STATUS_ANSWERED)
    client.db.items = {1: pending, 2: done}
    answered = []

    def fake_answer(db, item, question, answer):
        answered.append((item.id, question, answer))
        item.status = fw.STATUS_ANSWERED

    monkeypatch.setattr(admin, "answer_forward", fake_answer)

    assert client.post("/admin/api/forwarded/9/answer", json={"question": "S", "answer": "C"}, headers=h).status_code == 404
    assert client.post("/admin/api/forwarded/2/answer", json={"question": "S", "answer": "C"}, headers=h).status_code == 409
    assert client.post("/admin/api/forwarded/1/answer", json={"question": " ", "answer": "C"}, headers=h).status_code == 422

    r = client.post("/admin/api/forwarded/1/answer", json={"question": " Soru? ", "answer": " Cevap. "}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == fw.STATUS_ANSWERED
    assert answered == [(1, "Soru?", "Cevap.")]
    assert client.post("/admin/api/forwarded/1/close", headers=h).status_code == 409  # artık beklemiyor

    client.db.items[3] = _pending(id=3)
    r = client.post("/admin/api/forwarded/3/close", headers=h)
    assert r.status_code == 200 and r.json()["status"] == fw.STATUS_CLOSED and r.json()["email"] is None


def test_admin_forwarded_rejects_unknown_status(client):
    r = client.get("/admin/api/forwarded?status=hepsi", headers={"Authorization": "Bearer anahtar"})
    assert r.status_code == 422


# ------------------------------------------------ e-postayla (kişisel) cevap


def test_answer_by_email_sends_only_to_student(monkeypatch):
    sent = []
    monkeypatch.setattr(fw, "send_email", lambda to, subject, body, **kw: sent.append((to, body, kw)))
    item = _pending()
    fw.answer_by_email(item, "Yarın 14.00'te odama gelebilirsiniz.")
    assert sent[0][0] == "a@ornek.edu.tr" and "Yarın 14.00" in sent[0][1]
    assert "Sıkça Sorulan Sorular" not in sent[0][1]  # SSS'de yayımlanmadı
    assert sent[0][2] == {"no_reply": True} and "yanıtlanamaz" in sent[0][1]
    assert (item.status, item.answer_channel, item.faq_id) == (fw.STATUS_ANSWERED, "eposta", None)
    assert item.answer is None  # kişisel cevap saklanmaz
    assert item.email is None and item.email_sent_at is not None


def test_answer_by_email_requires_address_and_working_mail(monkeypatch):
    monkeypatch.setattr(fw, "send_email", lambda *a, **kw: pytest.fail("gönderilmemeli"))
    item = _pending(email=None)
    with pytest.raises(fw.NoStudentEmail):
        fw.answer_by_email(item, "Cevap.")
    assert item.status == fw.STATUS_PENDING

    def broken(*a, **kw):
        raise ConnectionError("sunucu yok")

    monkeypatch.setattr(fw, "send_email", broken)
    item = _pending()
    with pytest.raises(ConnectionError):
        fw.answer_by_email(item, "Cevap.")
    # Gönderilemedi: cevap kaydedilmez, soru beklemede kalır, adres silinmez
    assert item.status == fw.STATUS_PENDING and item.answer is None and item.email == "a@ornek.edu.tr"


def test_admin_answer_by_email_endpoint(client, monkeypatch):
    h = {"Authorization": "Bearer anahtar"}
    client.db.items = {1: _pending(id=1, email=None, answer=None, answer_channel=None),
                       2: _pending(id=2, answer=None, answer_channel=None),
                       3: _pending(id=3, answer=None, answer_channel=None)}
    monkeypatch.setattr(admin, "answer_forward", lambda *a: pytest.fail("SSS'ye eklenmemeli"))
    body = {"answer": "Kişisel cevap.", "channel": "eposta"}

    r = client.post("/admin/api/forwarded/1/answer", json=body, headers=h)
    assert r.status_code == 409 and "e-posta adresi bırakmadı" in r.json()["detail"]

    def not_configured(*a, **kw):
        raise EmailNotConfigured("yok")

    monkeypatch.setattr(fw, "send_email", not_configured)
    assert client.post("/admin/api/forwarded/2/answer", json=body, headers=h).status_code == 503
    assert client.db.items[2].status == fw.STATUS_PENDING and client.db.commits == 0

    monkeypatch.setattr(fw, "send_email", lambda *a, **kw: None)
    r = client.post("/admin/api/forwarded/3/answer", json=body, headers=h)
    assert r.status_code == 200 and r.json()["answer_channel"] == "eposta" and r.json()["faq"] is None
    # SSS seçeneğinde soru metni zorunlu
    r = client.post("/admin/api/forwarded/2/answer", json={"answer": "C", "channel": "sss"}, headers=h)
    assert r.status_code == 422


def test_admin_delete_forwarded(client):
    h = {"Authorization": "Bearer anahtar"}
    deleted = []
    client.db.items = {4: _pending(id=4)}
    client.db.delete = deleted.append
    assert client.delete("/admin/api/forwarded/9", headers=h).status_code == 404
    r = client.delete("/admin/api/forwarded/4", headers=h)
    assert r.status_code == 200 and deleted == [client.db.items[4]] and client.db.commits == 1
