"""Yönetici hesapları: e-posta + şifreyle giriş, oturumlar, davet ve şifre sıfırlama.

- Şifreler scrypt ile özetlenip saklanır (Python'un kendi kütüphanesi; ek paket yok).
- Oturum: tarayıcıya rastgele bir değer (çerez) verilir, veritabanında yalnızca SHA-256
  özeti tutulur. Çıkışta, şifre değişince ya da hesap pasif yapılınca oturum hemen biter.
- Davet ve şifre sıfırlama tek kullanımlık, süreli e-posta bağlantılarıyla yapılır.
  Bağlantıdaki değer adresin # kısmındadır; sunucuya (ve erişim kayıtlarına) gitmez.
- İsteğe bağlı doğrulama uygulaması (TOTP, RFC 6238: Google/Microsoft Authenticator vb.):
  açıksa şifreden sonra 6 haneli kod istenir. Telefon kaybolursa tek kullanımlık yedek
  kodlar ya da başka bir yöneticinin sıfırlaması kullanılır.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import struct
import time
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core import config
from app.core.mailer import EmailNotConfigured, describe_error, send_email
from app.models.document import AdminSession, AdminToken, AdminUser

logger = logging.getLogger(__name__)

SESSION_HOURS = 8
INVITE_HOURS = 72
RESET_HOURS = 1
PURPOSE_INVITE = "davet"
PURPOSE_RESET = "sifirlama"
PURPOSE_LOGIN_2FA = "giris"  # Şifre doğru, doğrulama kodu bekleniyor
LOGIN_2FA_MINUTES = 5

TOTP_ISSUER = "İME Asistanı"
TOTP_DIGITS = 6
TOTP_PERIOD = 30
TOTP_WINDOW = 1  # Telefon saatindeki küçük kaymalar için ±1 adım (±30 sn)
RECOVERY_CODE_COUNT = 10

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128

# scrypt: ~16 MB bellek, ~50 ms; kaba kuvvet denemesini pahalı kılar
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SCRYPT_LEN = 2**14, 8, 1, 64


class AuthError(Exception):
    """Kullanıcıya gösterilecek açıklamayla birlikte doğrulama hatası."""


# ------------------------------------------------------------------ şifre


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_SCRYPT_LEN
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        # Hesap yoksa ya da şifre belirlenmemişse de aynı süre harcanır (zamanlama
        # farkından hangi e-postaların kayıtlı olduğu anlaşılmasın)
        hash_password(password)
        return False
    try:
        _algo, n, r, p, salt, digest = stored.split("$")
        expected = bytes.fromhex(digest)
        actual = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


def password_problem(password: str, email: str = "") -> str | None:
    """Şifre kurallara uymuyorsa nedeni, uyuyorsa None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Şifre en az {MIN_PASSWORD_LENGTH} karakter olmalıdır."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Şifre en fazla {MAX_PASSWORD_LENGTH} karakter olabilir."
    if len(set(password)) < 4:
        return "Şifre çok basit; farklı karakterler kullanın."
    local = email.split("@")[0].lower()
    if local and len(local) >= 4 and local in password.lower():
        return "Şifre e-posta adresinizi içermemelidir."
    return None


def normalize_email(email: str) -> str:
    return email.strip().lower()


# ---------------------------------------------------------------- oturum


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def authenticate(db: Session, email: str, password: str) -> AdminUser | None:
    user = db.query(AdminUser).filter(AdminUser.email == normalize_email(email)).first()
    ok = verify_password(password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        return None
    return user


def create_session(db: Session, user: AdminUser, now: datetime | None = None) -> str:
    """Yeni oturum açar; çereze yazılacak değeri döndürür."""
    now = now or datetime.utcnow()
    token = secrets.token_urlsafe(32)
    db.add(
        AdminSession(
            token_hash=_digest(token), user_id=user.id, created_at=now,
            expires_at=now + timedelta(hours=SESSION_HOURS),
        )
    )
    user.last_login_at = now
    # Süresi dolmuş oturumlar burada temizlenir (ayrı bir görev gerekmez)
    db.query(AdminSession).filter(AdminSession.expires_at < now).delete(synchronize_session=False)
    db.commit()
    return token


def user_for_session(db: Session, token: str | None, now: datetime | None = None) -> AdminUser | None:
    if not token:
        return None
    now = now or datetime.utcnow()
    session = db.get(AdminSession, _digest(token))
    if session is None or session.expires_at <= now:
        return None
    user = db.get(AdminUser, session.user_id)
    if user is None or not user.is_active:
        return None
    return user


def end_session(db: Session, token: str | None) -> None:
    if token:
        db.query(AdminSession).filter(AdminSession.token_hash == _digest(token)).delete(
            synchronize_session=False
        )
        db.commit()


def end_all_sessions(db: Session, user_id: int, keep_token: str | None = None) -> None:
    q = db.query(AdminSession).filter(AdminSession.user_id == user_id)
    if keep_token:
        q = q.filter(AdminSession.token_hash != _digest(keep_token))
    q.delete(synchronize_session=False)


# ------------------------------------------------------ davet / sıfırlama


def create_link_token(db: Session, user: AdminUser, purpose: str, now: datetime | None = None) -> str:
    """Tek kullanımlık bağlantı değeri. Aynı kişinin önceki bağlantıları geçersiz olur."""
    now = now or datetime.utcnow()
    db.query(AdminToken).filter(
        AdminToken.user_id == user.id,
        AdminToken.used_at.is_(None),
        AdminToken.purpose.in_((PURPOSE_INVITE, PURPOSE_RESET)),
    ).update({AdminToken.used_at: now}, synchronize_session=False)
    token = secrets.token_urlsafe(32)
    hours = INVITE_HOURS if purpose == PURPOSE_INVITE else RESET_HOURS
    db.add(
        AdminToken(
            token_hash=_digest(token), user_id=user.id, purpose=purpose, created_at=now,
            expires_at=now + timedelta(hours=hours),
        )
    )
    db.commit()
    return token


def link_url(base_url: str, token: str) -> str:
    base = (config.PUBLIC_BASE_URL or base_url).rstrip("/")
    return f"{base}/admin#sifre={token}"


def set_password_with_token(db: Session, token: str, password: str, now: datetime | None = None) -> AdminUser:
    now = now or datetime.utcnow()
    row = db.get(AdminToken, _digest(token)) if token else None
    if (
        row is None or row.purpose not in (PURPOSE_INVITE, PURPOSE_RESET)
        or row.used_at is not None or row.expires_at <= now
    ):
        raise AuthError("Bağlantı geçersiz ya da süresi dolmuş. Yeni bir bağlantı isteyin.")
    user = db.get(AdminUser, row.user_id)
    if user is None or not user.is_active:
        raise AuthError("Bu hesap kullanıma kapalı.")
    problem = password_problem(password, str(user.email))
    if problem:
        raise AuthError(problem)
    user.password_hash = hash_password(password)
    user.password_changed_at = now
    row.used_at = now
    end_all_sessions(db, user.id)  # Şifre değişti: açık oturumlar kapanır
    db.commit()
    return user


def change_password(db: Session, user: AdminUser, current: str, new: str, keep_token: str | None) -> None:
    if not verify_password(current, user.password_hash):
        raise AuthError("Mevcut şifre hatalı.")
    problem = password_problem(new, str(user.email))
    if problem:
        raise AuthError(problem)
    user.password_hash = hash_password(new)
    user.password_changed_at = datetime.utcnow()
    end_all_sessions(db, user.id, keep_token=keep_token)  # Diğer tarayıcılardaki oturumlar
    db.commit()


def send_link_email(user: AdminUser, url: str, purpose: str, inviter: str | None = None) -> bool:
    """Davet/sıfırlama bağlantısını e-postayla gönderir; gönderilemezse False."""
    if purpose == PURPOSE_INVITE:
        subject = "İME Asistanı yönetici ekranına davet"
        intro = (
            f"{inviter} sizi İME Asistanı yönetici ekranına ekledi.\n\n" if inviter
            else "İME Asistanı yönetici ekranına eklendiniz.\n\n"
        )
        body = (
            f"Merhaba {user.name},\n\n{intro}"
            "Şifrenizi belirlemek için aşağıdaki bağlantıyı açın "
            f"(bağlantı {INVITE_HOURS} saat geçerlidir ve bir kez kullanılabilir):\n\n{url}\n\n"
            f"Giriş için e-posta adresiniz: {user.email}\n\n"
            "Bu daveti beklemiyorsanız bu e-postayı dikkate almayın.\n"
            "Bu e-posta otomatik olarak gönderilmiştir."
        )
    else:
        subject = "İME Asistanı yönetici şifre sıfırlama"
        body = (
            f"Merhaba {user.name},\n\n"
            "Yönetici ekranı şifrenizi sıfırlamak için aşağıdaki bağlantıyı açın "
            f"(bağlantı {RESET_HOURS} saat geçerlidir ve bir kez kullanılabilir):\n\n{url}\n\n"
            "Bu isteği siz yapmadıysanız bu e-postayı dikkate almayın; şifreniz değişmez.\n"
            "Bu e-posta otomatik olarak gönderilmiştir."
        )
    try:
        send_email(str(user.email), subject, body)
        return True
    except EmailNotConfigured:
        return False
    except Exception as exc:
        logger.error("Yönetici bağlantı e-postası gönderilemedi: %s", describe_error(exc))
        return False


# ------------------------------------------------- doğrulama uygulaması (TOTP)


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _secret_bytes(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)


def totp_code(secret: str, step: int) -> str:
    """RFC 6238/4226: HMAC-SHA1 ile 6 haneli kod."""
    digest = hmac.new(_secret_bytes(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**TOTP_DIGITS).zfill(TOTP_DIGITS)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // TOTP_PERIOD)


def match_totp(secret: str, code: str, now: float | None = None, last_step: int | None = None) -> int | None:
    """Kod geçerliyse adımını döndürür. Daha önce kullanılmış adım (last_step ve öncesi)
    kabul edilmez: dinlenen bir kod ikinci kez kullanılamaz."""
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != TOTP_DIGITS:
        return None
    step = current_step(now)
    for candidate in range(step - TOTP_WINDOW, step + TOTP_WINDOW + 1):
        if last_step is not None and candidate <= last_step:
            continue
        if hmac.compare_digest(totp_code(secret, candidate), code):
            return candidate
    return None


def otpauth_uri(user: AdminUser, secret: str) -> str:
    label = quote(f"{TOTP_ISSUER}:{user.email}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(TOTP_ISSUER)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )


def qr_svg(data: str) -> str:
    import segno  # Yalnızca kurulum ekranında gerekir

    return segno.make(data, error="m").svg_inline(scale=5, dark="#000", light="#fff")


def begin_totp_setup(db: Session, user: AdminUser) -> dict:
    """Yeni gizli anahtar üretir (henüz açılmaz; kod doğrulanınca açılır)."""
    if user.totp_enabled:
        raise AuthError("Doğrulama uygulaması zaten açık.")
    secret = new_totp_secret()
    user.totp_secret = secret
    db.commit()
    uri = otpauth_uri(user, secret)
    # Elle girmek için 4'erli gruplar
    return {"secret": " ".join(secret[i : i + 4] for i in range(0, len(secret), 4)), "uri": uri, "qr_svg": qr_svg(uri)}


def _new_recovery_codes() -> tuple[list[str], str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # karışan karakterler (0/o, 1/l/i) yok
    codes = ["".join(secrets.choice(alphabet) for _ in range(10)) for _ in range(RECOVERY_CODE_COUNT)]
    shown = [f"{c[:5]}-{c[5:]}" for c in codes]
    return shown, json.dumps([_digest(c) for c in codes])


def _normalize_recovery(code: str) -> str:
    return "".join(ch for ch in code.lower() if ch.isalnum())


def enable_totp(db: Session, user: AdminUser, code: str, now: float | None = None) -> list[str]:
    """Kurulumu tamamlar; bir kez gösterilecek yedek kodları döndürür."""
    if user.totp_enabled:
        raise AuthError("Doğrulama uygulaması zaten açık.")
    if not user.totp_secret:
        raise AuthError("Önce kurulumu başlatın.")
    step = match_totp(str(user.totp_secret), code, now)
    if step is None:
        raise AuthError("Kod hatalı. Uygulamadaki güncel kodu girin; telefonun saatinin doğru olduğundan emin olun.")
    shown, stored = _new_recovery_codes()
    user.totp_enabled = True
    user.totp_last_step = step
    user.recovery_codes = stored
    db.commit()
    return shown


def disable_totp(db: Session, user: AdminUser) -> None:
    user.totp_enabled = False
    user.totp_secret = None
    user.totp_last_step = None
    user.recovery_codes = None
    db.commit()


def verify_second_factor(db: Session, user: AdminUser, code: str, now: float | None = None) -> bool:
    """Uygulama kodu ya da (bir kez kullanılabilen) yedek kod."""
    if not user.totp_enabled or not user.totp_secret:
        return False
    step = match_totp(str(user.totp_secret), code, now, last_step=user.totp_last_step)
    if step is not None:
        user.totp_last_step = step
        db.commit()
        return True
    remaining = json.loads(str(user.recovery_codes or "[]"))
    digest = _digest(_normalize_recovery(code))
    if any(hmac.compare_digest(digest, h) for h in remaining):
        user.recovery_codes = json.dumps([h for h in remaining if h != digest])
        db.commit()
        return True
    return False


def recovery_codes_left(user: AdminUser) -> int:
    return len(json.loads(str(user.recovery_codes or "[]"))) if user.totp_enabled else 0


def create_login_challenge(db: Session, user: AdminUser, now: datetime | None = None) -> str:
    """Şifre doğrulandı, kod bekleniyor: 5 dakika geçerli tek kullanımlık değer."""
    now = now or datetime.utcnow()
    db.query(AdminToken).filter(
        AdminToken.user_id == user.id, AdminToken.purpose == PURPOSE_LOGIN_2FA,
        AdminToken.used_at.is_(None),
    ).update({AdminToken.used_at: now}, synchronize_session=False)
    token = secrets.token_urlsafe(32)
    db.add(AdminToken(
        token_hash=_digest(token), user_id=user.id, purpose=PURPOSE_LOGIN_2FA, created_at=now,
        expires_at=now + timedelta(minutes=LOGIN_2FA_MINUTES),
    ))
    db.commit()
    return token


def challenge_user(db: Session, challenge: str, now: datetime | None = None) -> tuple[AdminToken, AdminUser] | None:
    now = now or datetime.utcnow()
    row = db.get(AdminToken, _digest(challenge)) if challenge else None
    if row is None or row.purpose != PURPOSE_LOGIN_2FA or row.used_at is not None or row.expires_at <= now:
        return None
    user = db.get(AdminUser, row.user_id)
    if user is None or not user.is_active:
        return None
    return row, user
