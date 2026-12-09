"""Botun cevaplayamadığı sorunun öğrenci tarafından İME danışmanına iletilmesi."""

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.api.deps import DbSession, client_ip
from app.api.schemas import ForwardEmailRequest, ForwardRequest
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import ForwardedQuestion
from app.services.forward_service import (
    STATUS_PENDING,
    attach_email,
    create_forward,
    email_token,
    has_pending,
    is_valid_email,
    notify_advisor,
    verify_email_token,
    verify_forward_token,
)

# Danışmana iletme: IP başına saatte 5, günde 10 (yönetici kuyruğunu doldurmayı zorlaştırır)
forward_rate_limiter = SlidingWindowRateLimiter([(3600, 5), (24 * 3600, 10)])

router = APIRouter(prefix="/chat/forward")


def _clean_email(raw: str | None) -> str | None:
    email = (raw or "").strip()
    if not email:
        return None
    if not is_valid_email(email):
        raise HTTPException(status_code=422, detail="Geçerli bir e-posta adresi girin.")
    return email


@router.post("", status_code=201)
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


@router.post("/{forward_id}/email")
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
