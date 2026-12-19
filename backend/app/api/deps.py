"""Route'ların ortak bağımlılıkları: veritabanı oturumu, istemci IP'si ve yönetici girişi."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core import config
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import AdminUser
from app.services.admin_auth_service import user_for_session

DbSession = Annotated[Session, Depends(get_db)]


def client_ip(request: Request) -> str:
    # Yayında Caddy'nin ilettiği gerçek IP'dir: uvicorn --proxy-headers ile çalışır
    # (Dockerfile). Başka bir vekil kullanılırsa yalnızca ona güvenilmelidir.
    return request.client.host if request.client else "bilinmiyor"


# Yönetici oturum çerezi (yalnızca /admin altında gönderilir)
ADMIN_COOKIE = "ime_admin"
# Yönetici API'si bu başlığı ister: başka bir siteden gelen form/bağlantı istekleri
# (CSRF) bu başlığı ekleyemez, tarayıcı çerezi kendiliğinden gönderse de reddedilir.
ADMIN_REQUEST_HEADER = "X-Requested-With"
ADMIN_REQUEST_VALUE = "ime-admin"

# Hatalı giriş denemeleri: IP başına 10 dakikada en fazla 10, hesap başına 15 dakikada 5
failed_admin_logins = SlidingWindowRateLimiter([(600, 10)])
failed_account_logins = SlidingWindowRateLimiter([(900, 5)])


def require_admin_request(request: Request) -> None:
    if request.headers.get(ADMIN_REQUEST_HEADER) != ADMIN_REQUEST_VALUE:
        raise HTTPException(status_code=403, detail="Geçersiz istek.")


def must_set_up_2fa(user: AdminUser) -> bool:
    return config.REQUIRE_ADMIN_2FA and not user.totp_enabled


def require_signed_in(request: Request, db: DbSession) -> AdminUser:
    """Giriş yapmış ve hesabı etkin yönetici; yoksa 401. Doğrulama uygulaması kurulu
    olmayabilir: yalnızca kurulum ve "ben kimim" uçları için."""
    require_admin_request(request)
    user = user_for_session(db, request.cookies.get(ADMIN_COOKIE))
    if user is None:
        raise HTTPException(status_code=401, detail="Oturum açmanız gerekiyor.")
    return user


SignedInAdmin = Annotated[AdminUser, Depends(require_signed_in)]


def require_admin(user: SignedInAdmin) -> AdminUser:
    """Paneli kullanabilen yönetici: girişi yapmış ve doğrulama uygulamasını kurmuş."""
    if must_set_up_2fa(user):
        raise HTTPException(
            status_code=403, detail="Devam etmek için doğrulama uygulamasını kurmanız gerekiyor."
        )
    return user


CurrentAdmin = Annotated[AdminUser, Depends(require_admin)]
