"""Yönetici girişi ve hesapları: giriş/çıkış, şifre belirleme ve sıfırlama, yönetici
ekleme ve pasif yapma. Hesap yönetimi tüm yöneticilere açıktır.

İlk yönetici komut satırından eklenir:  python -m app.scripts.create_admin
"""

from datetime import datetime
from types import SimpleNamespace

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response

from app.api.deps import (
    ADMIN_COOKIE,
    CurrentAdmin,
    DbSession,
    SignedInAdmin,
    client_ip,
    failed_account_logins,
    failed_admin_logins,
    must_set_up_2fa,
    require_admin_request,
)
from app.api.schemas import (
    AdminChangePassword,
    AdminEmail,
    AdminLogin,
    AdminSetPassword,
    AdminTotpCode,
    AdminTotpDisable,
    AdminTotpLogin,
    AdminUserCreate,
    AdminUserUpdate,
)
from app.core import config
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import AdminUser
from app.services import admin_auth_service as auth
from app.services import audit_service as audit
from app.services.forward_service import is_valid_email

router = APIRouter(prefix="/admin/api", tags=["yönetici girişi"], dependencies=[Depends(require_admin_request)])

# "Şifremi unuttum": IP başına saatte 5 (başkasına e-posta yağdırılmasın)
reset_requests = SlidingWindowRateLimiter([(3600, 5)])

TOO_MANY = "Çok fazla hatalı deneme. Lütfen 15 dakika sonra tekrar deneyin."


def _user_dict(u: AdminUser) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "name": u.name,
        "is_active": u.is_active,
        "has_password": bool(u.password_hash),
        "totp_enabled": bool(u.totp_enabled),
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
    }


def _secure_cookie(request: Request) -> bool:
    return request.url.scheme == "https" or config.PUBLIC_BASE_URL.startswith("https://")


# -------------------------------------------------------------------- giriş


def _check_not_blocked(ip: str, email: str) -> None:
    if (
        failed_admin_logins.check(ip, record=False) is not None
        or failed_account_logins.check(email, record=False) is not None
    ):
        raise HTTPException(status_code=429, detail=TOO_MANY)


def _count_failure(ip: str, email: str) -> None:
    failed_admin_logins.check(ip)
    failed_account_logins.check(email)


def _start_session(request: Request, response: Response, db, user: AdminUser) -> dict:
    audit.record(db, user, "Giriş yaptı")
    token = auth.create_session(db, user)
    response.set_cookie(
        ADMIN_COOKIE, token, max_age=auth.SESSION_HOURS * 3600, path="/admin",
        httponly=True, samesite="strict", secure=_secure_cookie(request),
    )
    return _me_dict(user)


@router.post("/auth/login")
def login(payload: AdminLogin, request: Request, response: Response, db: DbSession):
    """Şifre doğruysa oturum açılır; doğrulama uygulaması açık hesaplarda önce
    {"totp_required": true, "challenge": ...} döner ve kod /auth/login/totp ile istenir."""
    ip = client_ip(request)
    email = auth.normalize_email(payload.email)
    _check_not_blocked(ip, email)
    user = auth.authenticate(db, email, payload.password)
    if user is None:
        _count_failure(ip, email)  # başarısız denemeyi say
        raise HTTPException(status_code=401, detail="E-posta adresi veya şifre hatalı.")
    if user.totp_enabled:
        return {"totp_required": True, "challenge": auth.create_login_challenge(db, user)}
    return _start_session(request, response, db, user)


@router.post("/auth/login/totp")
def login_totp(payload: AdminTotpLogin, request: Request, response: Response, db: DbSession):
    found = auth.challenge_user(db, payload.challenge)
    if found is None:
        raise HTTPException(status_code=401, detail="Giriş süresi doldu. Lütfen e-posta ve şifrenizi yeniden girin.")
    challenge, user = found
    ip = client_ip(request)
    _check_not_blocked(ip, str(user.email))
    if not auth.verify_second_factor(db, user, payload.code):
        _count_failure(ip, str(user.email))  # kodlar da hesap başına deneme sınırına tabi
        raise HTTPException(status_code=401, detail="Doğrulama kodu hatalı.")
    challenge.used_at = datetime.utcnow()
    return _start_session(request, response, db, user)


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: DbSession):
    auth.end_session(db, request.cookies.get(ADMIN_COOKIE))
    response.delete_cookie(ADMIN_COOKIE, path="/admin")
    return {"detail": "Çıkış yapıldı."}


def _me_dict(user: AdminUser) -> dict:
    return {**_user_dict(user), "recovery_codes_left": auth.recovery_codes_left(user),
            "must_set_up_2fa": must_set_up_2fa(user)}


@router.get("/auth/me")
def me(user: SignedInAdmin):
    return _me_dict(user)


# ------------------------------------------------- doğrulama uygulaması


@router.post("/auth/totp/setup")
def totp_setup(user: SignedInAdmin, db: DbSession):
    """QR kod ve elle girilecek anahtar; kod doğrulanana kadar açılmaz."""
    try:
        return auth.begin_totp_setup(db, user)
    except auth.AuthError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


@router.post("/auth/totp/enable")
def totp_enable(payload: AdminTotpCode, user: SignedInAdmin, db: DbSession):
    try:
        codes = auth.enable_totp(db, user, payload.code)
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    audit.record(db, user, "Doğrulama uygulamasını açtı")
    db.commit()
    return {"recovery_codes": codes, "user": _me_dict(user)}


@router.post("/auth/totp/disable")
def totp_disable(payload: AdminTotpDisable, request: Request, user: CurrentAdmin, db: DbSession):
    """Kapatmak için şifre ve güncel kod (ya da yedek kod) gerekir."""
    ip = client_ip(request)
    _check_not_blocked(ip, str(user.email))
    if not auth.verify_password(payload.password, user.password_hash) or not auth.verify_second_factor(
        db, user, payload.code
    ):
        _count_failure(ip, str(user.email))
        raise HTTPException(status_code=400, detail="Şifre ya da doğrulama kodu hatalı.")
    auth.disable_totp(db, user)
    audit.record(db, user, "Doğrulama uygulamasını kapattı")
    db.commit()
    return _me_dict(user)


@router.post("/auth/password")
def change_password(payload: AdminChangePassword, request: Request, user: CurrentAdmin, db: DbSession):
    try:
        auth.change_password(
            db, user, payload.current_password, payload.new_password,
            keep_token=request.cookies.get(ADMIN_COOKIE),
        )
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    audit.record(db, user, "Şifresini değiştirdi")
    db.commit()
    return {"detail": "Şifreniz değiştirildi. Diğer cihazlardaki oturumlar kapatıldı."}


# ------------------------------------------------------ şifre sıfırlama


@router.post("/auth/forgot")
def forgot_password(
    payload: AdminEmail, request: Request, db: DbSession, background_tasks: BackgroundTasks
):
    """Kayıtlı ve etkin bir hesapsa sıfırlama bağlantısı e-postayla gider. Cevap her
    durumda aynıdır (hangi adreslerin kayıtlı olduğu anlaşılmasın); e-posta da cevaptan
    sonra gönderilir, yoksa kayıtlı adreste cevabın gecikmesi bunu ele verirdi."""
    if reset_requests.check(client_ip(request)) is not None:
        raise HTTPException(status_code=429, detail="Çok fazla istek. Lütfen daha sonra tekrar deneyin.")
    email = auth.normalize_email(payload.email)
    user = db.query(AdminUser).filter(AdminUser.email == email).first()
    if user is not None and user.is_active:
        purpose = auth.PURPOSE_RESET if user.password_hash else auth.PURPOSE_INVITE
        token = auth.create_link_token(db, user, purpose)
        # Oturum kapandıktan sonra çalışır: veritabanı nesnesi değil, kopyası verilir
        recipient = SimpleNamespace(email=str(user.email), name=str(user.name))
        background_tasks.add_task(
            auth.send_link_email, recipient, auth.link_url(str(request.base_url), token), purpose
        )
    return {"detail": "Adres kayıtlıysa şifre sıfırlama bağlantısı e-postayla gönderildi."}


@router.post("/auth/set-password")
def set_password(payload: AdminSetPassword, db: DbSession):
    try:
        user = auth.set_password_with_token(db, payload.token, payload.password)
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    audit.record(db, user, "E-postadaki bağlantıyla şifre belirledi")
    db.commit()
    return {"detail": "Şifreniz belirlendi. Şimdi giriş yapabilirsiniz."}


# -------------------------------------------------------------- yöneticiler


def _get_user(db, user_id: int) -> AdminUser:
    user = db.get(AdminUser, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Yönetici bulunamadı.")
    return user


def _send_link(request: Request, db, user: AdminUser, inviter: AdminUser) -> dict:
    """Davet (şifresi yoksa) ya da sıfırlama bağlantısı. E-posta gidemezse bağlantı
    ekleyen yöneticiye gösterilir; kendisi iletebilir."""
    purpose = auth.PURPOSE_RESET if user.password_hash else auth.PURPOSE_INVITE
    url = auth.link_url(str(request.base_url), auth.create_link_token(db, user, purpose))
    emailed = auth.send_link_email(user, url, purpose, inviter=str(inviter.name))
    return {"user": _user_dict(user), "emailed": emailed, "link": None if emailed else url}


@router.get("/users")
def list_users(_user: CurrentAdmin, db: DbSession):
    return [_user_dict(u) for u in db.query(AdminUser).order_by(AdminUser.name).all()]


@router.post("/users", status_code=201)
def create_user(payload: AdminUserCreate, request: Request, user: CurrentAdmin, db: DbSession):
    email = auth.normalize_email(payload.email)
    if not is_valid_email(email):
        raise HTTPException(status_code=422, detail="Geçerli bir e-posta adresi girin.")
    if db.query(AdminUser).filter(AdminUser.email == email).first():
        raise HTTPException(status_code=409, detail="Bu e-posta adresiyle bir yönetici zaten var.")
    new = AdminUser(email=email, name=payload.name.strip(), is_active=True, created_at=datetime.utcnow())
    db.add(new)
    audit.record(db, user, "Yönetici ekledi", email)
    db.commit()
    return _send_link(request, db, new, user)


@router.post("/users/{user_id}/link")
def send_user_link(user_id: int, request: Request, user: CurrentAdmin, db: DbSession):
    """Yeniden davet ya da şifre sıfırlama bağlantısı gönderir."""
    target = _get_user(db, user_id)
    if not target.is_active:
        raise HTTPException(status_code=409, detail="Pasif hesaba bağlantı gönderilemez.")
    audit.record(db, user, "Şifre bağlantısı gönderdi", str(target.email))
    db.commit()
    return _send_link(request, db, target, user)


@router.post("/users/{user_id}/reset-2fa")
def reset_user_totp(user_id: int, user: CurrentAdmin, db: DbSession):
    """Telefonunu kaybeden yöneticinin doğrulama uygulamasını kapatır (girişte yalnızca
    şifre istenir; kendisi yeniden kurar). Kendi hesabınız için Hesabım bölümünü kullanın."""
    target = _get_user(db, user_id)
    if target.id == user.id:
        raise HTTPException(status_code=409, detail="Kendi doğrulamanızı buradan sıfırlayamazsınız.")
    auth.disable_totp(db, target)
    auth.end_all_sessions(db, target.id)
    audit.record(db, user, "Doğrulama uygulamasını sıfırladı", str(target.email))
    db.commit()
    return _user_dict(target)


@router.patch("/users/{user_id}")
def update_user(user_id: int, payload: AdminUserUpdate, user: CurrentAdmin, db: DbSession):
    target = _get_user(db, user_id)
    if payload.is_active is False and target.id == user.id:
        raise HTTPException(status_code=409, detail="Kendi hesabınızı pasif yapamazsınız.")
    if payload.name is not None:
        target.name = payload.name.strip()
        audit.record(db, user, "Yönetici adını değiştirdi", str(target.email))
    if payload.is_active is not None:
        target.is_active = payload.is_active
        if not payload.is_active:
            auth.end_all_sessions(db, target.id)  # Açık oturumları hemen kapanır
        audit.record(
            db, user, "Hesabı etkinleştirdi" if payload.is_active else "Hesabı pasif yaptı", str(target.email)
        )
    db.commit()
    return _user_dict(target)


@router.delete("/users/{user_id}")
def delete_user(user_id: int, user: CurrentAdmin, db: DbSession):
    target = _get_user(db, user_id)
    if target.id == user.id:
        raise HTTPException(status_code=409, detail="Kendi hesabınızı silemezsiniz.")
    auth.end_all_sessions(db, target.id)
    audit.record(db, user, "Yönetici sildi", str(target.email))
    db.delete(target)
    db.commit()
    return {"detail": "Yönetici silindi."}
