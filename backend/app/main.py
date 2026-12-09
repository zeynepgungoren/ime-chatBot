import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv

# Kök dizindeki .env dosyasını, ayarları okuyan modüllerden önce yükle
load_dotenv(dotenv_path=Path(__file__).resolve().parents[2] / ".env")

import groq
from app.admin import router as admin_router
from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import ForwardedQuestion, Template
from app.scripts.nightly import NightlyAlreadyRunning, run_nightly
from app.services.faq_service import list_faq, log_question, suggest_faq
from app.services.forward_service import (
    STATUS_PENDING,
    attach_email,
    create_forward,
    email_token,
    forward_token,
    has_pending,
    is_valid_email,
    notify_advisor,
    verify_email_token,
    verify_forward_token,
)
from app.services.rag_service import (
    condense_question,
    embed_query,
    generate_chat_response,
    is_no_answer,
)
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

logger = logging.getLogger("uvicorn.error")


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


# ------------------------------------------------------------------- ayarlar
# Gece görevinin (belge güncelleme + SSS) çalıştığı saat (yerel saat);
# NIGHTLY_JOBS_ENABLED=false zamanlayıcıyı kapatır.
NIGHTLY_JOB_HOUR = _env_int("NIGHTLY_JOB_HOUR", 3)
NIGHTLY_JOBS_ENABLED = os.getenv("NIGHTLY_JOBS_ENABLED", "true").lower() != "false"

# IP başına soru sınırı (0 = sınırsız). Groq'un ücretsiz katmanı günde 200 bin token
# veriyor; bir cevap ~5.500 token harcadığı için bu ~36 cevap eder. Sınır, tek kişinin
# kotayı tüketmesini zorlaştırır.
RATE_LIMIT_PER_MINUTE = _env_int("RATE_LIMIT_PER_MINUTE", 6)
RATE_LIMIT_PER_DAY = _env_int("RATE_LIMIT_PER_DAY", 60)

# Arayüz aynı adresten sunulduğu için CORS gerekmez. Başka bir alan adından
# çağrılacaksa virgülle ayırarak yazılır: ALLOWED_ORIGINS=https://ime.ornek.edu.tr
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]

# /docs (Swagger) geliştirme için açık; yayında ENABLE_API_DOCS=false yapılmalı
ENABLE_API_DOCS = os.getenv("ENABLE_API_DOCS", "true").lower() != "false"

MAX_QUESTION_CHARS = 500


# ------------------------------------------------------------- gece görevi
def _seconds_until(hour: int) -> float:
    now = datetime.now()
    next_run = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if next_run <= now:
        next_run += timedelta(days=1)
    return (next_run - now).total_seconds()


async def _nightly_loop() -> None:
    while True:
        await asyncio.sleep(_seconds_until(NIGHTLY_JOB_HOUR))
        try:
            report = await asyncio.to_thread(run_nightly)
            logger.info("Gece görevi tamamlandı: %s", report)
        except NightlyAlreadyRunning:
            logger.info("Gece görevi zaten (elle) çalışıyor, bu tur atlandı")
        except Exception:
            logger.exception("Gece görevi başarısız")


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(_nightly_loop()) if NIGHTLY_JOBS_ENABLED else None
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


# --------------------------------------------------------------- uygulama
app = FastAPI(
    title="BAÜN CENG İME Asistanı API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_API_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
)

if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Client-Id"],
    )

# Arayüz yalnızca kendi dosyalarını ve kendi API'sini kullanır
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    # Swagger (/docs) dış CDN'den yüklendiği için CSP yalnızca bizim sayfalara
    if not request.url.path.startswith(("/docs", "/openapi.json")):
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    # Arayüz dosyaları her açılışta sunucuya sorulur (değişmediyse 304 döner).
    # Aksi hâlde tarayıcı güncellemeden sonra eski JS'yi yeni HTML ile kullanabiliyor.
    if request.url.path in ("/", "/admin") or request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "no-cache")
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


DbSession = Annotated[Session, Depends(get_db)]

chat_rate_limiter = SlidingWindowRateLimiter(
    [(60, RATE_LIMIT_PER_MINUTE), (24 * 3600, RATE_LIMIT_PER_DAY)]
)


def client_ip(request: Request) -> str:
    # Not: Bir ters vekil (nginx vb.) arkasında çalışırken gerçek IP
    # X-Forwarded-For'dan, yalnızca güvenilen vekil için okunmalıdır.
    return request.client.host if request.client else "bilinmiyor"


def enforce_chat_rate_limit(request: Request) -> None:
    retry_after = chat_rate_limiter.check(client_ip(request))
    if retry_after is not None:
        minutes = max(1, round(retry_after / 60))
        raise HTTPException(
            status_code=429,
            detail=f"Çok sık soru gönderildi. Lütfen yaklaşık {minutes} dakika sonra tekrar deneyin.",
            headers={"Retry-After": str(retry_after)},
        )


# Aynı anda tek soru: bir kullanıcının sorusu cevaplanırken yeni sorusu reddedilir
# (ör. ikinci bir sekmeden). Kullanıcı, arayüzün tarayıcıda sakladığı ve bütün
# sekmelerde ortak olan X-Client-Id ile tanınır; başlık yoksa IP kullanılır. IP tek
# başına anahtar yapılmaz: kampüs ağında birçok öğrenci aynı IP'yi paylaşır.
# Bellek içidir; rate limit gibi tek süreçli (tek worker) kurulum içindir.
_active_chats: set[str] = set()
_active_chats_lock = threading.Lock()


def chat_owner_key(request: Request) -> str:
    client_id = request.headers.get("X-Client-Id", "").strip()
    if client_id and len(client_id) <= 64:
        return f"id:{client_id}"
    return f"ip:{client_ip(request)}"


def _start_chat(key: str) -> bool:
    with _active_chats_lock:
        if key in _active_chats:
            return False
        _active_chats.add(key)
        return True


def _finish_chat(key: str) -> None:
    with _active_chats_lock:
        _active_chats.discard(key)


# -------------------------------------------------------------- arayüz
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    """Öğrenci arayüzü (sohbet + Sıkça Sorulan Sorular)."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin", include_in_schema=False)
def admin_page():
    """Yönetici ekranı. Veriler /admin/api altından ADMIN_TOKEN ile alınır."""
    if not os.getenv("ADMIN_TOKEN"):
        raise HTTPException(status_code=404)
    return FileResponse(STATIC_DIR / "admin.html")


app.include_router(admin_router)


# ------------------------------------------------------------------- API
class HistoryTurn(BaseModel):
    question: str = Field(max_length=MAX_QUESTION_CHARS)
    answer: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    # Takip soruları için son soru-cevaplar (eskiden yeniye); arayüz son 3'ü gönderir
    history: list[HistoryTurn] = Field(default_factory=list, max_length=5)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/chat", dependencies=[Depends(enforce_chat_rate_limit)])
def chat_endpoint(
    payload: ChatRequest, request: Request, db: DbSession, background_tasks: BackgroundTasks
):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Soru metni boş olamaz.")

    key = chat_owner_key(request)
    if not _start_chat(key):
        raise HTTPException(
            status_code=409,
            detail="Önceki sorunuz hâlâ cevaplanıyor. Cevap geldikten sonra yeni soru sorabilirsiniz.",
        )
    try:
        return _answer_chat(question, payload, db, background_tasks)
    finally:
        _finish_chat(key)


def _answer_chat(
    question: str, payload: ChatRequest, db: Session, background_tasks: BackgroundTasks
):
    query_vec: list[float] | None = None
    try:
        # "Peki Makine'de?" gibi takip sorularını geçmişe bakarak bağımsız soruya
        # çevir; arama, cevap ve kayıt bu hâliyle yapılır (geçmiş yoksa çağrı yok)
        history = [t.model_dump() for t in payload.history]
        question = condense_question(question, history)
        query_vec = embed_query(question)
        result = generate_chat_response(db, question, query_vec=query_vec)
    except groq.APIError as exc:
        rate_limited = isinstance(exc, groq.RateLimitError)
        if rate_limited:
            logger.warning("Groq kullanım sınırına ulaşıldı")
        else:
            logger.exception("Groq isteği başarısız")
        return llm_unavailable_response(db, question, query_vec, rate_limited)

    # Soru kaydı cevap gönderildikten sonra arka planda yapılır; kullanıcı beklemez.
    # SSS listesi bu kayıtlardan gece görevinde derlenir.
    background_tasks.add_task(log_question, question, result, query_vec)

    # Bot cevaplayamadıysa öğrenciye soruyu İME Komisyonu'na iletme seçeneği sunulur.
    # Anahtar sorunun (bağımsız hâline) bağlıdır; /chat/forward yalnızca bunu kabul eder.
    token = forward_token(question) if is_no_answer(result["answer"], result["sources"]) else None
    if token:
        result = {**result, "forward": {"question": question, "token": token}}
    return result


class ForwardRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    token: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=254)  # isteğe bağlı


class ForwardEmailRequest(BaseModel):
    token: str = Field(min_length=1, max_length=128)
    email: str = Field(min_length=3, max_length=254)


# Danışmana iletme: IP başına saatte 5, günde 10 (yönetici kuyruğunu doldurmayı zorlaştırır)
forward_rate_limiter = SlidingWindowRateLimiter([(3600, 5), (24 * 3600, 10)])


def _clean_email(raw: str | None) -> str | None:
    email = (raw or "").strip()
    if not email:
        return None
    if not is_valid_email(email):
        raise HTTPException(status_code=422, detail="Geçerli bir e-posta adresi girin.")
    return email


@app.post("/chat/forward", status_code=201)
def forward_question(
    payload: ForwardRequest, request: Request, db: DbSession, background_tasks: BackgroundTasks
):
    """Botun cevaplayamadığı soruyu İME danışmanına iletir; e-posta isteğe bağlıdır.

    Dönen email_token ile öğrenci sonradan /chat/forward/{id}/email'e e-posta bırakabilir.
    """
    email = _clean_email(payload.email)
    if not verify_forward_token(payload.question, payload.token):
        raise HTTPException(
            status_code=400,
            detail="Bu soru iletilemiyor. Lütfen sorunuzu yeniden sorun.",
        )
    retry_after = forward_rate_limiter.check(client_ip(request))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Çok fazla soru iletildi. Lütfen daha sonra tekrar deneyin.",
            headers={"Retry-After": str(retry_after)},
        )
    is_new_question = not has_pending(db, payload.question)
    item = create_forward(db, payload.question, email)
    db.commit()
    if is_new_question:
        # Danışmana bildirim; SMTP beklemesin diye cevap döndükten sonra gönderilir
        background_tasks.add_task(notify_advisor, payload.question, f"{request.base_url}admin")
    detail = "Sorunuz İME danışmanına iletildi. Cevaplandığında Sıkça Sorulan Sorular'da yayımlanacak."
    if email:
        detail += " Cevap ayrıca e-posta adresinize gönderilecek."
    return {"detail": detail, "id": item.id, "email_token": email_token(int(item.id))}


@app.post("/chat/forward/{forward_id}/email")
def forward_add_email(forward_id: int, payload: ForwardEmailRequest, db: DbSession):
    """İletilmiş soruya, cevap gelince bildirilmek üzere e-posta ekler."""
    email = _clean_email(payload.email)
    if email is None:
        raise HTTPException(status_code=422, detail="Geçerli bir e-posta adresi girin.")
    if not verify_email_token(forward_id, payload.token):
        raise HTTPException(status_code=400, detail="E-posta bu soruya eklenemiyor.")
    item = db.get(ForwardedQuestion, forward_id)
    if item is None or str(item.status) != STATUS_PENDING:
        raise HTTPException(
            status_code=409,
            detail="Bu soru artık beklemiyor; cevabı Sıkça Sorulan Sorular'da bulabilirsiniz.",
        )
    attach_email(db, item, email)
    db.commit()
    return {"detail": "E-posta adresiniz kaydedildi. Cevap geldiğinde size gönderilecek."}


def llm_unavailable_response(
    db: Session, question: str, query_vec: list[float] | None, rate_limited: bool
) -> JSONResponse:
    """Dil modeli yanıt veremediğinde soruya benzeyen SSS başlıklarını önerir.

    Öneriler cevap yerine geçmez: dil modeli olmadan iki sorunun aynı olup olmadığı
    bilinemez, öğrenci başlığın kendi sorusu olup olmadığına kendisi bakar.
    Bu sorular kaydedilmez (cevaplanan/cevaplanamayan istatistiğini bozmasın).
    Takip sorusu çevrilemediyse yalnızca son soru aranır.
    """
    if query_vec is None:
        query_vec = embed_query(question)
    suggestions = suggest_faq(db, query_vec)
    if suggestions:
        detail = (
            "Asistan şu anda yanıt veremiyor. Sorunuza benzeyen sıkça sorulan sorular "
            "aşağıda; sorunuzla aynıysa cevabına bakabilirsiniz."
        )
    elif rate_limited:
        detail = (
            "Asistan şu anda yoğun (günlük kullanım sınırına ulaşıldı). "
            "Lütfen daha sonra tekrar deneyin."
        )
    else:
        detail = "Asistan şu anda yanıt veremiyor. Lütfen birkaç dakika sonra tekrar deneyin."
    return JSONResponse(
        status_code=503,
        content=jsonable_encoder({"detail": detail, "suggestions": suggestions}),
    )


@app.get("/documents")
def list_templates(db: DbSession):
    items = db.query(Template).all()
    return [
        {
            "id": t.id,
            "name": t.name,
            "file_path": t.file_path,
            "file_format": t.file_format,
        }
        for t in items
    ]


@app.get("/faq")
def faq_endpoint(db: DbSession):
    """Sıkça Sorulan Sorular: herkese açık, anonim; en çok sorulan en üstte.
    Her gece güncellenir (yeni sorular gün içinde değil, ertesi gün görünür)."""
    return list_faq(db)
