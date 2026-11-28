"""Yönetici erişimi ve gece görevi raporlama testleri (ağ/veritabanı gerektirmez)."""

import pytest
from fastapi.testclient import TestClient

import app.admin as admin
import app.main as main
import app.scripts.nightly as nightly
from app.core.rate_limit import SlidingWindowRateLimiter


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(admin, "_failed_logins", SlidingWindowRateLimiter([(600, 3)]))
    return TestClient(main.app)


def test_admin_disabled_without_token(client, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    assert client.get("/admin").status_code == 404
    assert client.get("/admin/api/summary").status_code == 404


def test_admin_rejects_wrong_or_missing_token(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "dogru-anahtar")
    assert client.get("/admin").status_code == 200  # sayfa açılır, veri token ister
    assert client.get("/admin/api/summary").status_code == 401
    r = client.get("/admin/api/summary", headers={"Authorization": "Bearer yanlis"})
    assert r.status_code == 401


def test_admin_blocks_after_repeated_failures(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "dogru-anahtar")
    bad = {"Authorization": "Bearer yanlis"}
    codes = [client.get("/admin/api/faq", headers=bad).status_code for _ in range(4)]
    assert codes == [401, 401, 401, 429]
    # Engellenince doğru anahtar da bekletilir (kaba kuvvet denemesini yavaşlatır)
    ok = {"Authorization": "Bearer dogru-anahtar"}
    assert client.get("/admin/api/faq", headers=ok).status_code == 429


def test_admin_accepts_correct_token(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "dogru-anahtar")
    monkeypatch.setattr(nightly, "_run_lock", nightly.threading.Lock())
    nightly._run_lock.acquire()  # görev çalışıyormuş gibi
    try:
        r = client.post("/admin/api/nightly/run", headers={"Authorization": "Bearer dogru-anahtar"})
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

    monkeypatch.setattr(nightly.smtplib, "SMTP", FakeSMTP)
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
    monkeypatch.setenv("ADMIN_TOKEN", "dogru-anahtar")
    ok = {"Authorization": "Bearer dogru-anahtar"}
    r = client.patch("/admin/api/faq/1", json={"answer": ""}, headers=ok)
    assert r.status_code == 422
    r = client.patch("/admin/api/faq/1", json={"answer": "x" * 4001}, headers=ok)
    assert r.status_code == 422


def test_questions_rejects_unknown_status(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "dogru-anahtar")
    r = client.get(
        "/admin/api/questions?status=hepsi", headers={"Authorization": "Bearer dogru-anahtar"}
    )
    assert r.status_code == 422
