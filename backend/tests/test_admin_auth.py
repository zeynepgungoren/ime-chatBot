"""Yönetici girişi: şifre, oturum, davet/sıfırlama bağlantısı ve hesap yönetimi.

Yalnızca yönetici tabloları bellek içi SQLite'ta oluşturulur (PostgreSQL gerekmez).
"""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.api.deps as deps
import app.api.routes.admin_auth as admin_auth
import app.main as main
import app.services.admin_auth_service as auth
from app.core import config
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import AdminAuditLog, AdminSession, AdminToken, AdminUser

H = {"X-Requested-With": "ime-admin"}
PASSWORD = "Uzun-ve-guclu-sifre-42"


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    tables = [AdminUser.__table__, AdminSession.__table__, AdminToken.__table__, AdminAuditLog.__table__]
    AdminUser.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _user(db, email="danisman@balikesir.edu.tr", name="Danışman", password=PASSWORD, active=True):
    user = AdminUser(email=email, name=name, is_active=active, created_at=datetime.utcnow(),
                     password_hash=auth.hash_password(password) if password else None)
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def client(db, monkeypatch):
    main.app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(deps, "failed_admin_logins", SlidingWindowRateLimiter([(600, 10)]))
    monkeypatch.setattr(deps, "failed_account_logins", SlidingWindowRateLimiter([(900, 5)]))
    monkeypatch.setattr(admin_auth, "failed_admin_logins", deps.failed_admin_logins)
    monkeypatch.setattr(admin_auth, "failed_account_logins", deps.failed_account_logins)
    monkeypatch.setattr(admin_auth, "reset_requests", SlidingWindowRateLimiter([(3600, 5)]))
    sent = []
    monkeypatch.setattr(auth, "send_link_email", lambda user, url, purpose, inviter=None: sent.append(
        (user.email, url, purpose)) or True)
    c = TestClient(main.app, headers=H)
    c.sent = sent
    yield c
    main.app.dependency_overrides.pop(get_db, None)


def _login(client, email="danisman@balikesir.edu.tr", password=PASSWORD):
    return client.post("/admin/api/auth/login", json={"email": email, "password": password})


def _token_from(url: str) -> str:
    return url.split("#sifre=")[1]


# ------------------------------------------------------------------ şifre


def test_password_hash_roundtrip():
    stored = auth.hash_password(PASSWORD)
    assert stored.startswith("scrypt$") and PASSWORD not in stored
    assert auth.verify_password(PASSWORD, stored)
    assert not auth.verify_password(PASSWORD + "x", stored)
    assert not auth.verify_password(PASSWORD, None)  # şifresi belirlenmemiş hesap
    assert not auth.verify_password(PASSWORD, "bozuk")
    assert auth.hash_password(PASSWORD) != stored  # her özet ayrı tuzla


def test_password_rules():
    assert auth.password_problem("kisa") is not None
    assert auth.password_problem("aaaaaaaaaaaa") is not None
    assert auth.password_problem("danisman2026!", "danisman@balikesir.edu.tr") is not None
    assert auth.password_problem(PASSWORD, "danisman@balikesir.edu.tr") is None


# ------------------------------------------------------------- giriş/çıkış


def test_login_me_logout(client, db):
    _user(db)
    assert client.get("/admin/api/auth/me").status_code == 401

    r = _login(client, email="  Danisman@Balikesir.edu.tr ")  # büyük/küçük harf ve boşluk önemsiz
    assert r.status_code == 200 and r.json()["name"] == "Danışman"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/admin" in cookie
    # Veritabanında çerez değeri değil, yalnızca özeti durur
    raw = client.cookies.get(deps.ADMIN_COOKIE)
    assert db.get(AdminSession, auth._digest(raw)) is not None
    assert db.query(AdminSession).filter(AdminSession.token_hash == raw).first() is None

    assert client.get("/admin/api/auth/me").json()["email"] == "danisman@balikesir.edu.tr"

    client.post("/admin/api/auth/logout")
    assert client.get("/admin/api/auth/me").status_code == 401
    assert db.query(AdminSession).count() == 0


def test_login_rejects_wrong_password_inactive_and_unknown(client, db):
    _user(db)
    _user(db, email="eski@balikesir.edu.tr", active=False)
    assert _login(client, password="yanlis-sifre-123").status_code == 401
    assert _login(client, email="eski@balikesir.edu.tr").status_code == 401  # pasif hesap
    r = _login(client, email="yok@balikesir.edu.tr")
    assert r.status_code == 401 and r.json()["detail"] == "E-posta adresi veya şifre hatalı."


def test_login_blocked_after_repeated_failures_per_account(client, db):
    _user(db)
    codes = [_login(client, password=f"yanlis-sifre-{i}").status_code for i in range(6)]
    assert codes == [401] * 5 + [429]
    assert _login(client).status_code == 429  # doğru şifre de bekletilir (kaba kuvvet)


def test_session_expires(db):
    user = _user(db)
    start = datetime(2026, 12, 18, 9, 0)
    token = auth.create_session(db, user, now=start)
    assert auth.user_for_session(db, token, now=start + timedelta(hours=7)) is user
    assert auth.user_for_session(db, token, now=start + timedelta(hours=auth.SESSION_HOURS)) is None
    assert auth.user_for_session(db, "uydurma", now=start) is None


def test_csrf_header_required(client, db):
    _user(db)
    r = client.post("/admin/api/auth/login", json={"email": "danisman@balikesir.edu.tr", "password": PASSWORD},
                    headers={"X-Requested-With": ""})
    assert r.status_code == 403


# -------------------------------------------------------- davet / sıfırlama


def test_invite_set_password_and_login(client, db):
    _user(db)
    _login(client)
    r = client.post("/admin/api/users", json={"email": "Yeni@Balikesir.edu.tr", "name": " Yeni Kişi "})
    assert r.status_code == 201 and r.json()["emailed"] and r.json()["link"] is None
    assert r.json()["user"]["has_password"] is False
    (email, url, purpose), = client.sent
    assert email == "yeni@balikesir.edu.tr" and purpose == auth.PURPOSE_INVITE and "/admin#sifre=" in url

    assert client.post("/admin/api/users", json={"email": "yeni@balikesir.edu.tr", "name": "X"}).status_code == 409
    assert client.post("/admin/api/users", json={"email": "gecersiz", "name": "X"}).status_code == 422

    other = TestClient(main.app, headers=H)
    token = _token_from(url)
    r = other.post("/admin/api/auth/set-password", json={"token": token, "password": "kisa"})
    assert r.status_code == 400 and "en az" in r.json()["detail"]
    assert other.post("/admin/api/auth/set-password", json={"token": token, "password": PASSWORD}).status_code == 200
    # Bağlantı tek kullanımlık
    assert other.post("/admin/api/auth/set-password", json={"token": token, "password": PASSWORD}).status_code == 400
    assert _login(other, email="yeni@balikesir.edu.tr").status_code == 200


def test_link_shown_when_email_fails(client, db, monkeypatch):
    _user(db)
    _login(client)
    monkeypatch.setattr(auth, "send_link_email", lambda *a, **kw: False)
    r = client.post("/admin/api/users", json={"email": "yeni@balikesir.edu.tr", "name": "Yeni"})
    assert r.json()["emailed"] is False and "/admin#sifre=" in r.json()["link"]


def test_forgot_password_same_answer_and_reset(client, db):
    user = _user(db)
    known = client.post("/admin/api/auth/forgot", json={"email": "danisman@balikesir.edu.tr"})
    unknown = client.post("/admin/api/auth/forgot", json={"email": "yok@balikesir.edu.tr"})
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json()
    (email, url, purpose), = client.sent  # yalnızca kayıtlı adrese gider
    assert purpose == auth.PURPOSE_RESET

    old_session = auth.create_session(db, user)
    new_password = "Yepyeni-sifre-2027"
    assert client.post("/admin/api/auth/set-password",
                       json={"token": _token_from(url), "password": new_password}).status_code == 200
    assert auth.user_for_session(db, old_session) is None  # şifre değişince oturumlar kapanır
    assert _login(client).status_code == 401
    assert _login(client, password=new_password).status_code == 200


def test_reset_link_expires_and_new_link_invalidates_old(db):
    user = _user(db)
    start = datetime(2026, 12, 18, 9, 0)
    first = auth.create_link_token(db, user, auth.PURPOSE_RESET, now=start)
    with pytest.raises(auth.AuthError):  # 1 saat sonra geçersiz
        auth.set_password_with_token(db, first, PASSWORD, now=start + timedelta(hours=1, minutes=1))
    second = auth.create_link_token(db, user, auth.PURPOSE_RESET, now=start)
    with pytest.raises(auth.AuthError):  # yeni bağlantı eskisini geçersiz kılar
        auth.set_password_with_token(db, first, PASSWORD, now=start)
    auth.set_password_with_token(db, second, PASSWORD, now=start)


def test_change_password_keeps_current_session_only(client, db):
    user = _user(db)
    _login(client)
    other_device = auth.create_session(db, user)
    r = client.post("/admin/api/auth/password", json={"current_password": "yanlis", "new_password": "Baska-sifre-2027"})
    assert r.status_code == 400
    r = client.post("/admin/api/auth/password", json={"current_password": PASSWORD, "new_password": "Baska-sifre-2027"})
    assert r.status_code == 200
    assert client.get("/admin/api/auth/me").status_code == 200  # bu tarayıcı açık kalır
    assert auth.user_for_session(db, other_device) is None


# ---------------------------------------------------------- yöneticiler


def test_deactivate_and_delete_users(client, db):
    me = _user(db)
    other = _user(db, email="komisyon@balikesir.edu.tr", name="Komisyon")
    other_session = auth.create_session(db, other)
    _login(client)

    assert client.patch(f"/admin/api/users/{me.id}", json={"is_active": False}).status_code == 409
    assert client.delete(f"/admin/api/users/{me.id}").status_code == 409

    r = client.patch(f"/admin/api/users/{other.id}", json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert auth.user_for_session(db, other_session) is None  # oturumu hemen kapanır
    assert _login(client, email="komisyon@balikesir.edu.tr").status_code == 401
    assert client.post(f"/admin/api/users/{other.id}/link").status_code == 409

    assert [u["email"] for u in client.get("/admin/api/users").json()] == [
        "danisman@balikesir.edu.tr", "komisyon@balikesir.edu.tr"]
    assert client.delete(f"/admin/api/users/{other.id}").status_code == 200
    assert client.delete("/admin/api/users/999").status_code == 404


# ------------------------------------------------- doğrulama uygulaması


def test_totp_matches_rfc6238_vectors():
    # RFC 6238 Ek B (SHA1, anahtar "12345678901234567890"), 8 hane yerine son 6 hane
    secret = __import__("base64").b32encode(b"12345678901234567890").decode()
    assert auth.totp_code(secret, 59 // 30) == "287082"
    assert auth.totp_code(secret, 1111111109 // 30) == "081804"
    assert auth.totp_code(secret, 2000000000 // 30) == "279037"


def test_totp_window_and_replay():
    secret = auth.new_totp_secret()
    now = 1_800_000_000.0
    step = auth.current_step(now)
    assert auth.match_totp(secret, auth.totp_code(secret, step), now) == step
    assert auth.match_totp(secret, auth.totp_code(secret, step - 1), now) == step - 1  # 30 sn kayma
    assert auth.match_totp(secret, auth.totp_code(secret, step - 3), now) is None  # eski kod
    assert auth.match_totp(secret, auth.totp_code(secret, step), now, last_step=step) is None  # tekrar
    assert auth.match_totp(secret, "12a", now) is None


def _enable_totp(client, db, user):
    """Kurulum + etkinleştirme; (gizli anahtar, yedek kodlar)."""
    r = client.post("/admin/api/auth/totp/setup")
    assert r.status_code == 200 and r.json()["uri"].startswith("otpauth://totp/")
    assert "<svg" in r.json()["qr_svg"]
    db.refresh(user)
    secret = user.totp_secret
    wrong = client.post("/admin/api/auth/totp/enable", json={"code": "000000"})
    assert wrong.status_code == 400 and not user.totp_enabled
    r = client.post("/admin/api/auth/totp/enable", json={"code": auth.totp_code(secret, auth.current_step() - 1)})
    assert r.status_code == 200
    codes = r.json()["recovery_codes"]
    assert len(codes) == auth.RECOVERY_CODE_COUNT and r.json()["user"]["recovery_codes_left"] == 10
    db.refresh(user)
    assert all(c.replace("-", "") not in (user.recovery_codes or "") for c in codes)  # yalnızca özetleri
    return secret, codes


def test_login_with_totp(client, db):
    user = _user(db)
    _login(client)
    secret, codes = _enable_totp(client, db, user)
    assert client.post("/admin/api/auth/totp/setup").status_code == 409  # zaten açık
    client.post("/admin/api/auth/logout")

    other = TestClient(main.app, headers=H)
    r = _login(other)
    assert r.status_code == 200 and r.json()["totp_required"] is True
    assert deps.ADMIN_COOKIE not in other.cookies  # kod girilmeden oturum açılmaz
    challenge = r.json()["challenge"]

    bad = other.post("/admin/api/auth/login/totp", json={"challenge": challenge, "code": "123456"})
    assert bad.status_code == 401
    code = auth.totp_code(secret, auth.current_step())
    ok = other.post("/admin/api/auth/login/totp", json={"challenge": challenge, "code": code})
    assert ok.status_code == 200 and ok.json()["totp_enabled"] is True
    assert other.get("/admin/api/auth/me").status_code == 200
    # Aynı bekleme değeri ve aynı kod ikinci kez kullanılamaz
    assert other.post("/admin/api/auth/login/totp", json={"challenge": challenge, "code": code}).status_code == 401

    # Yedek kod: bir kez geçer
    third = TestClient(main.app, headers=H)
    ch = _login(third).json()["challenge"]
    assert third.post("/admin/api/auth/login/totp", json={"challenge": ch, "code": codes[0].upper()}).status_code == 200
    ch = _login(third).json()["challenge"]
    assert third.post("/admin/api/auth/login/totp", json={"challenge": ch, "code": codes[0]}).status_code == 401
    assert third.get("/admin/api/auth/me").json()["recovery_codes_left"] == 9


def test_totp_code_attempts_are_limited(client, db):
    user = _user(db)
    _login(client)
    _enable_totp(client, db, user)
    other = TestClient(main.app, headers=H)
    ch = _login(other).json()["challenge"]
    codes = [other.post("/admin/api/auth/login/totp", json={"challenge": ch, "code": f"{i:06d}"}).status_code
             for i in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


def test_disable_totp_needs_password_and_code(client, db):
    user = _user(db)
    _login(client)
    secret, _ = _enable_totp(client, db, user)
    code = auth.totp_code(secret, auth.current_step() + 1)
    assert client.post("/admin/api/auth/totp/disable", json={"password": "yanlis", "code": code}).status_code == 400
    r = client.post("/admin/api/auth/totp/disable", json={"password": PASSWORD, "code": code})
    assert r.status_code == 200 and r.json()["totp_enabled"] is False
    assert "totp_required" not in _login(TestClient(main.app, headers=H)).json()


def test_other_admin_can_reset_lost_totp(client, db):
    me = _user(db)
    other = _user(db, email="komisyon@balikesir.edu.tr", name="Komisyon")
    other.totp_enabled, other.totp_secret = True, auth.new_totp_secret()
    db.commit()
    other_session = auth.create_session(db, other)
    _login(client)
    assert client.post(f"/admin/api/users/{me.id}/reset-2fa").status_code == 409
    r = client.post(f"/admin/api/users/{other.id}/reset-2fa")
    assert r.status_code == 200 and r.json()["totp_enabled"] is False
    assert auth.user_for_session(db, other_session) is None
    assert "totp_required" not in _login(TestClient(main.app, headers=H), email="komisyon@balikesir.edu.tr").json()


# ---------------------------------------------- zorunlu 2FA ve işlem kaydı


def test_panel_closed_until_totp_is_set_up(client, db, monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_ADMIN_2FA", True)
    user = _user(db)
    assert _login(client).json()["must_set_up_2fa"] is True
    for method, path in (("get", "/users"), ("get", "/questions"), ("get", "/audit"), ("post", "/nightly/run")):
        assert getattr(client, method)(f"/admin/api{path}").status_code == 403, path
    assert client.post("/admin/api/auth/password", json={
        "current_password": PASSWORD, "new_password": PASSWORD + "x"}).status_code == 403

    client.post("/admin/api/auth/totp/setup")
    code = auth.totp_code(user.totp_secret, auth.current_step())
    r = client.post("/admin/api/auth/totp/enable", json={"code": code})
    assert r.status_code == 200 and r.json()["user"]["must_set_up_2fa"] is False
    assert client.get("/admin/api/users").status_code == 200


def test_audit_records_who_did_what(client, db):
    _user(db)
    other = _user(db, email="komisyon@balikesir.edu.tr", name="Komisyon")
    _login(client)
    assert client.patch(f"/admin/api/users/{other.id}", json={"is_active": False}).status_code == 200
    assert client.delete(f"/admin/api/users/{other.id}").status_code == 200
    data = client.get("/admin/api/audit?limit=2").json()
    assert data["total"] == 3 and len(data["items"]) == 2
    assert data["items"][0] | {"id": 0, "created_at": ""} == {
        "id": 0, "created_at": "", "user": "Danışman", "action": "Yönetici sildi",
        "target": "komisyon@balikesir.edu.tr"}
    assert PASSWORD not in str(data)


def test_spoofed_host_cannot_steer_reset_link(client, db):
    _user(db)
    r = client.post("/admin/api/auth/forgot", json={"email": "danisman@balikesir.edu.tr"},
                    headers={"Host": "kotu-site.example"})
    assert r.status_code == 400 and client.sent == []
