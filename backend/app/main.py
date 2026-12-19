"""FastAPI uygulaması: ara katmanlar, hata yakalama, arayüz dosyaları, route'lar ve
arka plan görevleri (danışman bildirimi, gece görevi). Uçların kendisi app/api/routes altındadır.

Çalıştırma (backend klasöründen):  uvicorn app.main:app --reload
"""

import asyncio
import logging
import re
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError

from app.api.routes import admin, admin_auth, calendar, chat, feedback, forward, pages
from app.core import config
from app.services.forward_service import advisor_notify_loop
from app.services.nightly_service import nightly_loop

logger = logging.getLogger("uvicorn.error")


def strip_query_from_access_log(record: logging.LogRecord) -> bool:
    """Erişim günlüğüne adresin ? sonrası yazılmaz: yönetici panelindeki arama kutusuna
    yazılanlar (ör. bir öğrencinin adı) orada görünürdü."""
    if isinstance(record.args, tuple) and len(record.args) == 5:
        client, method, path, version, status = record.args
        record.args = (client, method, re.sub(r"\?.*", "", str(path)), version, status)
    return True


logging.getLogger("uvicorn.access").addFilter(strip_query_from_access_log)


@asynccontextmanager
async def lifespan(_: FastAPI):
    for problem in config.production_warnings():
        logger.warning("Güvenlik ayarı: %s", problem)
    # Arka plan görevleri: danışmana bekleyen soru bildirimi (mesai saatlerinde)
    # ve gece bakım görevi
    tasks = [asyncio.create_task(advisor_notify_loop())]
    if config.NIGHTLY_JOBS_ENABLED:
        tasks.append(asyncio.create_task(nightly_loop(config.NIGHTLY_JOB_HOUR)))
    yield
    for task in tasks:
        task.cancel()
    for task in tasks:
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title="BAÜN CENG İME Asistanı API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if config.ENABLE_API_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if config.ENABLE_API_DOCS else None,
)

if config.ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.ALLOWED_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Client-Id"],
    )

app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS, www_redirect=False)

# Arayüz yalnızca kendi dosyalarını ve kendi API'sini kullanır. Tek istisna şablon
# önizlemesi: Word/PowerPoint dosyaları Microsoft'un, Google Drive/Dokümanlar
# bağlantıları Google'ın görüntüleyicisinde sayfa içinde gösterilir.
PREVIEW_FRAME_SOURCES = (
    "https://view.officeapps.live.com https://drive.google.com https://docs.google.com"
)
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    f"connect-src 'self'; frame-src {PREVIEW_FRAME_SOURCES}; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    if config.IS_PRODUCTION:  # tarayıcı siteyi bundan sonra yalnızca HTTPS ile açar
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    # Swagger (/docs) dış CDN'den yüklendiği için CSP yalnızca bizim sayfalara
    if not request.url.path.startswith(("/docs", "/openapi.json")):
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    # Arayüz dosyaları her açılışta sunucuya sorulur (değişmediyse 304 döner).
    # Aksi hâlde tarayıcı güncellemeden sonra eski JS'yi yeni HTML ile kullanabiliyor.
    if request.url.path in ("/", "/admin") or request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "no-cache")
    # Öğrenci ve yönetici verisi tarayıcıda/vekilde saklanmasın (ortak bilgisayarlar)
    elif request.url.path.startswith(("/admin/api", "/chat")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(OperationalError)
async def database_unavailable(_: Request, exc: OperationalError):
    """Veritabanına ulaşılamazsa ham 500 yerine anlaşılır bir mesaj döner.
    Belgeler de SSS de veritabanında olduğu için bu durumda yedek cevap yoktur."""
    logger.error("Veritabanına ulaşılamadı: %s", exc.orig or exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Sistem şu anda kullanılamıyor. Lütfen birkaç dakika sonra tekrar deneyin."},
    )


app.mount("/static", StaticFiles(directory=pages.STATIC_DIR), name="static")
app.include_router(pages.router)
app.include_router(chat.router)
app.include_router(forward.router)
app.include_router(feedback.router)
app.include_router(calendar.router)
app.include_router(admin_auth.router)
app.include_router(admin.router)
