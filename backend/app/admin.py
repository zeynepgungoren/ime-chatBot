"""Yönetici API'si: soru analizi, soru üzerinden SSS düzenleme, komisyona iletilen
soruların cevaplanması ve gece görevi.

Erişim .env'deki ADMIN_TOKEN ile korunur ("Authorization: Bearer <token>").
ADMIN_TOKEN tanımlı değilse yönetici uçları tamamen kapalıdır (404).
"""

import json
import os
import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal

from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import FaqItem, ForwardedQuestion, NightlyRun, QuestionLog
from app.scripts.nightly import NightlyAlreadyRunning, is_nightly_running, run_nightly
from app.core.mailer import EmailNotConfigured
from app.services.forward_service import (
    CHANNEL_FAQ,
    STATUS_ANSWERED,
    STATUS_CLOSED,
    STATUS_PENDING,
    NoStudentEmail,
    answer_by_email,
    answer_forward,
    close_forward,
    delete_forward,
    notify_student,
)
from app.services.faq_service import (
    SOURCE_SEPARATOR,
    current_state,
    faq_for_log,
    is_stale,
    delete_question_log,
    restore_bot_answer,
    set_manual_answer,
    set_question,
)
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

# Yanlış token denemeleri: IP başına 10 dakikada en fazla 10
_failed_logins = SlidingWindowRateLimiter([(600, 10)])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "bilinmiyor"


def require_admin(request: Request) -> None:
    expected = os.getenv("ADMIN_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=404)
    ip = _client_ip(request)
    if _failed_logins.check(ip, record=False) is not None:
        raise HTTPException(status_code=429, detail="Çok fazla hatalı deneme. 10 dakika sonra tekrar deneyin.")
    auth = request.headers.get("Authorization", "")
    token = auth.removeprefix("Bearer ").strip()
    if not token or not secrets.compare_digest(token.encode(), expected.encode()):
        _failed_logins.check(ip)  # başarısız denemeyi say
        raise HTTPException(status_code=401, detail="Geçersiz yönetici anahtarı.")


router = APIRouter(prefix="/admin/api", dependencies=[Depends(require_admin)], tags=["yönetici"])
DbSession = Annotated[Session, Depends(get_db)]


def _run_dict(run: NightlyRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.id,
        "trigger": run.trigger,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "has_error": run.has_error,
        "report": json.loads(run.report) if run.report else None,
    }


@router.get("/summary")
def summary(db: DbSession, days: int = Query(14, ge=1, le=90)):
    """Genel sayılar ve son günlerin günlük soru dağılımı."""
    total, answered = db.query(
        func.count(QuestionLog.id),
        func.coalesce(func.sum(case((QuestionLog.is_answered, 1), else_=0)), 0),
    ).one()

    since = datetime.utcnow().date() - timedelta(days=days - 1)
    day = func.date(QuestionLog.created_at)
    rows = (
        db.query(day, func.count(QuestionLog.id), func.sum(case((QuestionLog.is_answered, 1), else_=0)))
        .filter(QuestionLog.created_at >= since)
        .group_by(day)
        .all()
    )
    by_day = {str(d): (int(n), int(a or 0)) for d, n, a in rows}
    daily = []
    for i in range(days):
        d = str(since + timedelta(days=i))
        n, a = by_day.get(d, (0, 0))
        daily.append({"date": d, "total": n, "answered": a, "unanswered": n - a})

    faq_total = db.query(func.count(FaqItem.id)).scalar()
    faq_hidden = db.query(func.count(FaqItem.id)).filter(FaqItem.is_approved.is_(False)).scalar()
    last_run = db.query(NightlyRun).order_by(NightlyRun.started_at.desc()).first()
    forwarded_pending = (
        db.query(func.count(ForwardedQuestion.id))
        .filter(ForwardedQuestion.status == STATUS_PENDING)
        .scalar()
    )

    return {
        "questions": {"total": total, "answered": int(answered), "unanswered": total - int(answered)},
        "daily": daily,
        "faq": {"total": faq_total, "hidden": faq_hidden},
        "forwarded_pending": forwarded_pending,
        "last_nightly_run": _run_dict(last_run),
        "nightly_running": is_nightly_running(),
    }


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/questions")
def questions(
    db: DbSession,
    days: int = Query(30, ge=1, le=3650),
    status: str = Query("all", pattern="^(all|answered|unanswered)$"),
    faq: str = Query("all", pattern="^(all|listed|hidden|none)$"),
    search: str = Query("", max_length=200),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Sorulan sorular ve botun verdiği cevaplar (en yeni üstte), denetim için.

    Kayıtlar değiştirilmez: botun o gün ne söylediğinin kaydıdır. Yanlış bir
    cevap, sorunun bağlı olduğu SSS başlığında düzeltilir (faq_id); her kayıtla
    birlikte o başlığın durumu da döner.
    faq: listed = SSS'de görünen, hidden = SSS'de gizli, none = başlığa bağlı değil.
    """
    since = datetime.utcnow() - timedelta(days=days)
    query = db.query(QuestionLog).filter(QuestionLog.created_at >= since)
    if status == "answered":
        query = query.filter(QuestionLog.is_answered.is_(True))
    elif status == "unanswered":
        query = query.filter(QuestionLog.is_answered.is_(False))
    if faq == "none":
        query = query.filter(QuestionLog.faq_id.is_(None))
    elif faq in ("listed", "hidden"):
        query = query.join(FaqItem, QuestionLog.faq_id == FaqItem.id).filter(
            FaqItem.is_approved.is_(faq == "listed")
        )
    if search.strip():
        pattern = f"%{_escape_like(search.strip())}%"
        query = query.filter(
            or_(
                QuestionLog.question.ilike(pattern, escape="\\"),
                QuestionLog.answer.ilike(pattern, escape="\\"),
            )
        )

    total = query.count()
    logs = query.order_by(QuestionLog.created_at.desc()).offset(offset).limit(limit).all()
    faq_ids = {log.faq_id for log in logs if log.faq_id is not None}
    # Danışmana iletilen sorular (aynı metin): kayıtta "iletildi / e-postayla cevaplandı" görünsün
    texts = {str(log.question) for log in logs if not log.is_answered}
    forwards: dict[str, ForwardedQuestion] = {}
    if texts:
        for fw in db.query(ForwardedQuestion).filter(ForwardedQuestion.question.in_(texts)):
            # Cevaplanan kayıt bekleyenden, yenisi eskisinden önce gelir
            current = forwards.get(str(fw.question))
            rank = (fw.status == STATUS_ANSWERED, fw.created_at)
            if current is None or rank > (current.status == STATUS_ANSWERED, current.created_at):
                forwards[str(fw.question)] = fw
    faqs = {f.id: f for f in db.query(FaqItem).filter(FaqItem.id.in_(faq_ids))} if faq_ids else {}
    active_doc_ids, template_paths = current_state(db)

    def faq_info(faq_id: int | None) -> dict | None:
        f = faqs.get(faq_id) if faq_id is not None else None
        if f is None:
            return None
        return _faq_dict(f, is_stale(f, active_doc_ids, template_paths))

    return {
        "total": total,
        "items": [
            {
                "id": log.id,
                "question": log.question,
                "answer": log.answer,
                "sources": str(log.sources).split(SOURCE_SEPARATOR) if log.sources else [],
                "is_answered": log.is_answered,
                "created_at": log.created_at,
                "faq": faq_info(log.faq_id),
                "forward": (
                    {"status": fw.status, "answer_channel": fw.answer_channel}
                    if (fw := forwards.get(str(log.question))) is not None
                    else None
                ),
            }
            for log in logs
        ],
    }


def _faq_dict(f: FaqItem, stale: bool) -> dict:
    return {
        "id": f.id,
        "category": f.category,
        "question": f.question,
        "answer": f.answer,
        "sources": str(f.reference_article).split(SOURCE_SEPARATOR) if f.reference_article else [],
        "ask_count": f.ask_count,
        "is_approved": f.is_approved,
        "is_manual": bool(f.is_manual),
        "is_stale": stale and not f.is_manual,  # gece görevi yenileyene kadar gizli
        "needs_review": stale and bool(f.is_manual),  # belge değişti, yönetici bakmalı
        "edited_at": f.edited_at,
        "updated_at": f.updated_at,
        "last_asked_at": f.last_asked_at,
    }


class FaqUpdate(BaseModel):
    is_approved: bool | None = None
    # Yöneticinin cevabı; verilirse botun cevabının yerine geçer
    answer: str | None = Field(default=None, min_length=1, max_length=4000)
    # SSS'de görünen soru metni; öğrencinin soru kaydı değişmez
    question: str | None = Field(default=None, min_length=1, max_length=500)


def _clean_text(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    if not value.strip():
        raise HTTPException(status_code=422, detail=f"{label} boş olamaz.")
    return value.strip()


def _apply_faq_update(db: Session, item: FaqItem, payload: "FaqUpdate", created: bool = False) -> None:
    answer = _clean_text(payload.answer, "Cevap")
    question = _clean_text(payload.question, "Soru")
    if question is not None:
        set_question(item, question)
    if answer is not None:
        set_manual_answer(db, item, answer)
        if created and payload.is_approved is None:
            item.is_approved = True  # Yöneticinin cevabı yazıldı: yayınlanabilir
    if payload.is_approved is not None:
        item.is_approved = payload.is_approved


@router.post("/questions/{log_id}/faq")
def update_question_faq(log_id: int, payload: FaqUpdate, db: DbSession):
    """Sorunun SSS başlığını düzenler veya gizler/gösterir.

    Soru henüz bir başlığa bağlı değilse önce bu sorudan bir başlık açılır
    (neredeyse aynı soru zaten başlıksa ona bağlanır). Böylece yönetici her
    soruyu, gece görevini beklemeden düzeltebilir veya gizleyebilir.
    """
    log = db.get(QuestionLog, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail="Soru kaydı bulunamadı.")
    _clean_text(payload.answer, "Cevap")  # boş metinle başlık açılmasın
    _clean_text(payload.question, "Soru")
    created = log.faq_id is None
    item = faq_for_log(db, log)
    _apply_faq_update(db, item, payload, created)
    db.commit()
    return _faq_response(db, item)


@router.delete("/questions/{log_id}")
def delete_question(log_id: int, db: DbSession):
    """Soru kaydını kalıcı olarak siler (isim gibi kişisel veri içeren kayıtlar için).
    Kalan SSS başlığını döndürür (yoksa faq: null)."""
    log = db.get(QuestionLog, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail="Soru kaydı bulunamadı.")
    item = delete_question_log(db, log)
    db.commit()
    return {"faq": _faq_response(db, item) if item is not None else None}


def _get_faq(db: Session, faq_id: int) -> FaqItem:
    item = db.get(FaqItem, faq_id)
    if item is None:
        raise HTTPException(status_code=404, detail="SSS başlığı bulunamadı.")
    return item


def _faq_response(db: Session, item: FaqItem) -> dict:
    active_doc_ids, template_paths = current_state(db)
    return _faq_dict(item, is_stale(item, active_doc_ids, template_paths))


@router.patch("/faq/{faq_id}")
def update_faq(faq_id: int, payload: FaqUpdate, db: DbSession):
    """SSS başlığını gizler/gösterir; sorusunu veya cevabını (yönetici cevabı) değiştirir."""
    item = _get_faq(db, faq_id)
    _apply_faq_update(db, item, payload)
    db.commit()
    return _faq_response(db, item)


@router.post("/faq/{faq_id}/restore-bot-answer")
def restore_faq_bot_answer(faq_id: int, db: DbSession):
    """Yöneticinin cevabını kaldırır, cevabı güncel belgelerden yeniden üretir."""
    item = _get_faq(db, faq_id)
    if not item.is_manual:
        raise HTTPException(status_code=409, detail="Bu başlığın cevabı zaten botun cevabı.")
    if not restore_bot_answer(db, item):
        raise HTTPException(
            status_code=422,
            detail="Bot güncel belgelerle bu soruya cevap üretemedi; yönetici cevabı korundu.",
        )
    db.commit()
    return _faq_response(db, item)


# ------------------------------------------------- komisyona iletilen sorular

FORWARD_STATUSES = {STATUS_PENDING, STATUS_ANSWERED, STATUS_CLOSED}


def _forward_dict(f: ForwardedQuestion) -> dict:
    faq = f.faq_item
    return {
        "id": f.id,
        "question": f.question,
        "email": f.email,
        "status": f.status,
        "created_at": f.created_at,
        "answered_at": f.answered_at,
        "email_sent_at": f.email_sent_at,
        "email_error": f.email_error,
        "answer": f.answer,
        "answer_channel": f.answer_channel,
        "faq": {"id": faq.id, "question": faq.question, "answer": faq.answer} if faq else None,
    }


def _get_forward(db: Session, forward_id: int) -> ForwardedQuestion:
    item = db.get(ForwardedQuestion, forward_id)
    if item is None:
        raise HTTPException(status_code=404, detail="İletilen soru bulunamadı.")
    return item


@router.get("/forwarded")
def forwarded_questions(
    db: DbSession,
    status: str = Query(STATUS_PENDING),
    limit: int = Query(100, ge=1, le=500),
):
    """Öğrencilerin İME Komisyonu'na ilettiği sorular. Bekleyenler eskiden yeniye
    (ilk gelen ilk cevaplansın), diğerleri yeniden eskiye."""
    if status not in FORWARD_STATUSES:
        raise HTTPException(status_code=422, detail="Bilinmeyen durum.")
    order = (
        ForwardedQuestion.created_at.asc()
        if status == STATUS_PENDING
        else ForwardedQuestion.created_at.desc()
    )
    items = (
        db.query(ForwardedQuestion)
        .filter(ForwardedQuestion.status == status)
        .order_by(order)
        .limit(limit)
        .all()
    )
    return [_forward_dict(f) for f in items]


class ForwardAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)
    # sss: SSS'de yayımla (öğrenci e-posta bıraktıysa ona da bildir);
    # eposta: kişisel cevap, yalnızca öğrencinin e-postasına gider
    channel: Literal["sss", "eposta"] = "sss"
    # SSS'de gösterilecek soru metni (yalnızca sss için; kişisel ayrıntılar çıkarılabilir)
    question: str = Field(default="", max_length=500)


@router.post("/forwarded/{forward_id}/answer")
def answer_forwarded(forward_id: int, payload: ForwardAnswer, db: DbSession):
    """Soruyu cevaplar: SSS'de yayımlar veya yalnızca öğrenciye e-postayla gönderir."""
    item = _get_forward(db, forward_id)
    if item.status != STATUS_PENDING:
        raise HTTPException(status_code=409, detail="Bu soru zaten cevaplanmış veya kapatılmış.")
    question, answer = payload.question.strip(), payload.answer.strip()
    if not answer:
        raise HTTPException(status_code=422, detail="Cevap boş olamaz.")

    if payload.channel == CHANNEL_FAQ:
        if not question:
            raise HTTPException(status_code=422, detail="SSS'de görünecek soru boş olamaz.")
        answer_forward(db, item, question, answer)
    else:
        try:
            answer_by_email(item, answer)
        except NoStudentEmail:
            raise HTTPException(
                status_code=409,
                detail="Öğrenci e-posta adresi bırakmadı; cevap e-postayla gönderilemez. "
                "Cevabı SSS'de yayımlayabilir veya soruyu silebilirsiniz.",
            )
        except EmailNotConfigured:
            raise HTTPException(
                status_code=503,
                detail="E-posta ayarları (SMTP) tanımlı değil; cevap gönderilmedi.",
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"E-posta gönderilemedi; cevap kaydedilmedi. ({exc.__class__.__name__}: {exc})"[:500],
            )
    db.commit()
    return _forward_dict(item)


@router.delete("/forwarded/{forward_id}")
def delete_forwarded(forward_id: int, db: DbSession):
    """İletilen soruyu siler. SSS'de yayımlanmış cevabı varsa o kalır (SSS'den
    kaldırmak için Soru-Cevap Kayıtları'nda gizlenir)."""
    item = _get_forward(db, forward_id)
    delete_forward(db, item)
    db.commit()
    return {"deleted": forward_id}


@router.post("/forwarded/{forward_id}/resend-email")
def resend_forwarded_email(forward_id: int, db: DbSession):
    """Gönderilemeyen cevap e-postasını yeniden dener."""
    item = _get_forward(db, forward_id)
    answer = item.answer or (item.faq_item.answer if item.faq_item is not None else None)
    if item.status != STATUS_ANSWERED or not item.email or not answer:
        raise HTTPException(status_code=409, detail="Gönderilecek bekleyen bir e-posta yok.")
    notify_student(item, str(answer))
    db.commit()
    return _forward_dict(item)


@router.post("/forwarded/{forward_id}/close")
def close_forwarded(forward_id: int, db: DbSession):
    """Soruyu cevaplamadan kapatır; öğrencinin e-posta adresi silinir."""
    item = _get_forward(db, forward_id)
    if item.status != STATUS_PENDING:
        raise HTTPException(status_code=409, detail="Bu soru zaten cevaplanmış veya kapatılmış.")
    close_forward(item)
    db.commit()
    return _forward_dict(item)


@router.get("/nightly-runs")
def nightly_runs(db: DbSession, limit: int = Query(20, ge=1, le=100)):
    runs = db.query(NightlyRun).order_by(NightlyRun.started_at.desc()).limit(limit).all()
    return [_run_dict(r) for r in runs]


def _run_manually() -> None:
    try:
        run_nightly(trigger="elle")
    except NightlyAlreadyRunning:
        pass


@router.post("/nightly/run", status_code=202)
def trigger_nightly(background_tasks: BackgroundTasks):
    """Gece görevini hemen (arka planda) başlatır."""
    if is_nightly_running():
        raise HTTPException(status_code=409, detail="Gece görevi zaten çalışıyor.")
    background_tasks.add_task(_run_manually)
    return {"status": "başlatıldı"}
