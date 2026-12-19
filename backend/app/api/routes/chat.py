"""Öğrenci sohbeti (/chat) ve herkese açık Sıkça Sorulan Sorular (/faq)."""

import logging
import threading

import groq
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import DbSession, client_ip
from app.api.schemas import MAX_QUESTION_CHARS, ChatRequest
from app.core import config
from app.core.rate_limit import SlidingWindowRateLimiter
from app.services.faq_service import (
    faq_chat_response,
    find_faq_answer,
    list_faq,
    log_question,
    mask_personal_data,
    suggest_faq,
)
from app.services.forward_service import forward_token
from app.services.rag_service import (
    embed_query,
    generate_chat_response,
    is_no_answer,
    present_answer,
    rewrite_question,
)

logger = logging.getLogger("uvicorn.error")

chat_rate_limiter = SlidingWindowRateLimiter(
    [(60, config.RATE_LIMIT_PER_MINUTE), (24 * 3600, config.RATE_LIMIT_PER_DAY)]
)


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


router = APIRouter()


@router.post("/chat", dependencies=[Depends(enforce_chat_rate_limit)])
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
    # Kişisel veriler (e-posta, telefon, öğrenci/TC no) sunucudan çıkmasın: bundan sonra
    # dil modeline giden ve kaydedilen her şey gizlenmiş metinden üretilir
    question = mask_personal_data(question)
    try:
        # Soru aramadan önce düzeltilir: yazım hataları, "Peki Makine'de?" gibi takip
        # soruları ve tek kelimelik sorular; arama, cevap ve kayıt bu hâliyle yapılır
        history = [
            {"question": mask_personal_data(t.question), "answer": mask_personal_data(t.answer)}
            for t in payload.history
        ]
        result = _answer_from_faq_or_documents(db, question, history)
        question, query_vec = result.pop("_question"), result.pop("_query_vec")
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

    # Bot cevaplayamadıysa öğrenciye soruyu İME danışmanına iletme seçeneği sunulur.
    # Anahtar sorunun (bağımsız hâline) bağlıdır; /chat/forward yalnızca bunu kabul eder.
    token = forward_token(question) if is_no_answer(result["answer"], result["sources"]) else None
    response = present_answer(result)
    # Sorunun kaydedilen hâli; geri bildirim de bununla gönderilir. Böylece yönetici bir
    # soruyu silince (kişisel veri) geri bildirimdeki kopyası da bulunup silinebilir.
    response["logged_question"] = mask_personal_data(question)[:MAX_QUESTION_CHARS]
    if token:
        response["forward"] = {"question": question, "token": token}
    return response


def _answer_from_faq_or_documents(db: Session, question: str, history: list[dict]) -> dict:
    """Soru SSS'de yayımlanmış bir soruyla aynıysa cevap oradan verilir (cevap
    üretilmez, hızlıdır); değilse belgelerden üretilir.

    1. Takip sorusu değilse ve soru bir SSS sorusuyla yazım farkı dışında aynıysa
       (büyük/küçük harf, noktalama) hiç dil modeli çağrılmaz.
    2. Soru düzeltilir (yazım hatası, takip sorusu); düzeltilmiş soru SSS'de aynı
       anlamdaki bir soruyla eşleşirse o cevap verilir (kısa bir dil modeli kararı).
    3. Eşleşme yoksa cevap belgelerden üretilir.
    Birden fazla soru içeren mesajlar SSS'de aranmaz (tek başlık hepsini cevaplamaz).
    Dönen sözlükte kayıt için _question ve _query_vec de bulunur.
    """
    if not history:
        raw_vec = embed_query(question)
        item = find_faq_answer(db, question, raw_vec, use_llm=False)
        if item is not None:
            return {**faq_chat_response(db, item, question), "_question": question, "_query_vec": raw_vec}

    question = rewrite_question(question, history)
    query_vec = embed_query(question)
    item = None if "\n" in question else find_faq_answer(db, question, query_vec)
    if item is not None:
        result = faq_chat_response(db, item, question)
    else:
        result = generate_chat_response(db, question, query_vec=query_vec)
    return {**result, "_question": question, "_query_vec": query_vec}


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


@router.get("/faq")
def faq_endpoint(db: DbSession):
    """Sıkça Sorulan Sorular: herkese açık, anonim; en çok sorulan en üstte."""
    return list_faq(db)
