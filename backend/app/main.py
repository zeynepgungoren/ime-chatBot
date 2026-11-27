import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from app.core.database import SessionLocal
from app.models.document import Template
from app.scripts.nightly import run_nightly
from app.services.faq_service import list_faq, log_question
from app.services.rag_service import embed_query, generate_chat_response
from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

# Kök dizindeki .env dosyasını açıkça yükle
env_path = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=env_path)

logger = logging.getLogger("uvicorn.error")

# Gece görevinin (belge güncelleme + SSS) çalıştığı saat (yerel saat). .env ile
# değiştirilebilir; NIGHTLY_JOBS_ENABLED=false zamanlayıcıyı kapatır.
NIGHTLY_JOB_HOUR = int(os.getenv("NIGHTLY_JOB_HOUR", "3"))
NIGHTLY_JOBS_ENABLED = os.getenv("NIGHTLY_JOBS_ENABLED", "true").lower() != "false"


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


app = FastAPI(title="BAÜN CENG İME Asistanı API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DbSession = Annotated[Session, Depends(get_db)]


class ChatRequest(BaseModel):
    question: str


STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    """Öğrenci arayüzü (sohbet + Sıkça Sorulan Sorular)."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/chat")
def chat_endpoint(payload: ChatRequest, db: DbSession, background_tasks: BackgroundTasks):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Soru metni boş olamaz.")

    query_vec = embed_query(question)
    result = generate_chat_response(db, question, query_vec=query_vec)

    # Soru kaydı cevap gönderildikten sonra arka planda yapılır; kullanıcı beklemez.
    # SSS listesi bu kayıtlardan gece görevinde derlenir.
    background_tasks.add_task(log_question, question, result, query_vec)
    return result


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
