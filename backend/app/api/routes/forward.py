"""Botun cevaplayamadığı sorunun öğrenci tarafından İME danışmanına iletilmesi."""

from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.api.deps import DbSession, client_ip
from app.api.schemas import ForwardRequest
from app.core.rate_limit import SlidingWindowRateLimiter
from app.services.forward_service import (
    create_forward,
    has_pending,
    is_valid_email,
    notify_advisor_pending,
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
    """Botun cevaplayamadığı soruyu İME danışmanına iletir. E-posta isteğe bağlıdır;
    verilirse cevap öğrenciye o adrese de gönderilir."""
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
    already_pending = has_pending(db, payload.question)
    item = create_forward(db, payload.question, email)
    if already_pending and item.advisor_notified_at is None:
        # Aynı soru (başka öğrenciden) zaten bekliyor: danışmana ayrıca bildirilmez
        item.advisor_notified_at = datetime.utcnow()
    db.commit()
    # Danışmana bildirim: SMTP beklemesin diye cevap döndükten sonra; bildirim saati
    # dışındaysa gönderilmez, zamanlayıcı saat başlayınca toplu gönderir
    background_tasks.add_task(notify_advisor_pending, f"{request.base_url}admin")
    # Danışman cevabı ya SSS'de yayımlar (e-posta bırakıldıysa öğrenciye de gönderilir)
    # ya da kişisel bir soruysa yalnızca e-postayla cevaplar
    if email:
        detail = (
            "Sorunuz İME danışmanına iletildi. Cevap e-posta adresinize gönderilecek; "
            "herkesi ilgilendiren bir soruysa Sıkça Sorulan Sorular'da da yayımlanabilir."
        )
    else:
        detail = (
            "Sorunuz İME danışmanına iletildi. Herkesi ilgilendiren bir soruysa cevabı "
            "Sıkça Sorulan Sorular'da yayımlanacak. Size özel cevap verilebilmesi için "
            "e-posta adresi bırakmanız gerekir."
        )
    return {"detail": detail, "id": item.id}

