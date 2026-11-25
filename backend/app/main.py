from pathlib import Path
from typing import Annotated

from app.core.database import SessionLocal
from app.models.document import FaqItem, Template
from app.services.rag_service import generate_chat_response
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session

# Kök dizindeki .env dosyasını açıkça yükle
env_path = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=env_path)

app = FastAPI(title="BAÜN CENG İME Asistanı API", version="1.0.0")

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


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/chat")
def chat_endpoint(payload: ChatRequest, db: DbSession):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Soru metni boş olamaz.")
    return generate_chat_response(db, question)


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
def list_faq(db: DbSession):
    items = db.query(FaqItem).filter(FaqItem.is_approved.is_(True)).all()
    return [
        {
            "id": f.id,
            "category": f.category,
            "question": f.question,
            "answer": f.answer,
            "reference_article": f.reference_article,
        }
        for f in items
    ]
