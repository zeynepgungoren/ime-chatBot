"""Route'ların ortak bağımlılıkları: veritabanı oturumu, istemci IP'si ve yönetici girişi."""

import os
import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter

DbSession = Annotated[Session, Depends(get_db)]


def client_ip(request: Request) -> str:
    # Not: Bir ters vekil (nginx, Caddy vb.) arkasında çalışırken gerçek IP
    # X-Forwarded-For'dan, yalnızca güvenilen vekil için okunmalıdır.
    return request.client.host if request.client else "bilinmiyor"


def admin_enabled() -> bool:
    """ADMIN_TOKEN tanımlı değilse yönetici ekranı ve uçları tamamen kapalıdır (404)."""
    return bool(os.getenv("ADMIN_TOKEN"))


# Yanlış token denemeleri: IP başına 10 dakikada en fazla 10
failed_admin_logins = SlidingWindowRateLimiter([(600, 10)])


def require_admin(request: Request) -> None:
    """Yönetici uçları "Authorization: Bearer <ADMIN_TOKEN>" ile korunur."""
    expected = os.getenv("ADMIN_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=404)
    ip = client_ip(request)
    if failed_admin_logins.check(ip, record=False) is not None:
        raise HTTPException(status_code=429, detail="Çok fazla hatalı deneme. 10 dakika sonra tekrar deneyin.")
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not token or not secrets.compare_digest(token.encode(), expected.encode()):
        failed_admin_logins.check(ip)  # başarısız denemeyi say
        raise HTTPException(status_code=401, detail="Geçersiz yönetici anahtarı.")
