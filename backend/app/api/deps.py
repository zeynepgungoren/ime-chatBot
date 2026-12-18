"""Route'ların ortak bağımlılıkları: veritabanı oturumu, istemci IP'si ve yönetici girişi."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import AdminUser
from app.services.admin_auth_service import user_for_session

DbSession = Annotated[Session, Depends(get_db)]


def client_ip(request: Request) -> str:
    # Not: Bir ters vekil (nginx, Caddy vb.) arkasında çalışırken gerçek IP
    # X-Forwarded-For'dan, yalnızca güvenilen vekil için okunmalıdır.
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


def require_admin(request: Request, db: DbSession) -> AdminUser:
    """Giriş yapmış ve hesabı etkin yönetici; yoksa 401."""
    require_admin_request(request)
    user = user_for_session(db, request.cookies.get(ADMIN_COOKIE))
    if user is None:
        raise HTTPException(status_code=401, detail="Oturum açmanız gerekiyor.")
    return user


CurrentAdmin = Annotated[AdminUser, Depends(require_admin)]
