"""Öğrenci geri bildirimi (/chat/feedback) ve şablon listesi (/templates)."""

from fastapi import APIRouter, HTTPException, Request

from app.api.deps import DbSession, client_ip
from app.api.schemas import FeedbackRequest
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import AnswerFeedback, Template
from app.services.faq_service import mask_personal_data

# Geri bildirim: IP başına saatte 30 (oylar tek tıkla gönderildiği için cömert)
feedback_rate_limiter = SlidingWindowRateLimiter([(3600, 30)])

router = APIRouter()


def _clean(text: str | None) -> str | None:
    text = (text or "").strip()
    return mask_personal_data(text) if text else None


@router.post("/chat/feedback", status_code=201)
def send_feedback(payload: FeedbackRequest, request: Request, db: DbSession):
    """Cevap oyu ya da genel geri bildirim; anonim saklanır."""
    if payload.rating == "genel" and not (payload.comment or "").strip():
        raise HTTPException(status_code=422, detail="Geri bildirim metni boş olamaz.")
    retry_after = feedback_rate_limiter.check(client_ip(request))
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Çok fazla geri bildirim gönderildi. Lütfen daha sonra tekrar deneyin.",
            headers={"Retry-After": str(retry_after)},
        )
    db.add(
        AnswerFeedback(
            rating=payload.rating,
            reason=payload.reason if payload.rating == "kotu" else None,
            comment=_clean(payload.comment),
            question=_clean(payload.question),
            answer=_clean(payload.answer),
        )
    )
    db.commit()
    return {"detail": "Geri bildiriminiz için teşekkürler."}


@router.get("/templates")
def list_templates(db: DbSession):
    """İME web sayfasındaki şablonlar (başvuru formu, rapor şablonu…), ada göre."""
    rows = db.query(Template).order_by(Template.name).all()
    return [{"name": t.name, "file_path": t.file_path, "file_format": t.file_format} for t in rows]
