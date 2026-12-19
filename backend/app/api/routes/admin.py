"""Yönetici API'si: soru analizi, soru üzerinden SSS düzenleme, danışmana iletilen
soruların cevaplanması ve gece görevi.

Erişim yönetici hesabıyla açılan oturumla korunur (admin_auth: e-posta + şifre).
"""

import json
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import CurrentAdmin, DbSession, require_admin
from app.api.schemas import FaqUpdate, ForwardAnswer
from app.core.mailer import EmailNotConfigured, describe_error
from app.models.document import AnswerFeedback, FaqItem, ForwardedQuestion, NightlyRun, QuestionLog
from app.services import audit_service as audit
from app.services import feedback_service, report_service
from app.services.faq_service import (
    SOURCE_SEPARATOR,
    current_state,
    delete_question_log,
    faq_for_log,
    is_stale,
    restore_bot_answer,
    set_manual_answer,
    set_question,
)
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
from app.services.nightly_service import is_nightly_running, run_in_background

router = APIRouter(prefix="/admin/api", dependencies=[Depends(require_admin)], tags=["yönetici"])

FORWARD_STATUSES = {STATUS_PENDING, STATUS_ANSWERED, STATUS_CLOSED}


# ------------------------------------------------------------ yanıt biçimleri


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


def _faq_dict(f: FaqItem, stale: bool) -> dict:
    return {
        "id": f.id,
        "category": f.category,
        "question": f.question,
        "answer": f.answer,
        "sources": str(f.reference_article).split(SOURCE_SEPARATOR) if f.reference_article else [],
        "ask_count": f.ask_count,
        "is_approved": f.is_approved,
        "awaiting_approval": bool(f.awaiting_approval),
        "is_manual": bool(f.is_manual),
        "is_stale": stale and not f.is_manual,  # gece görevi yenileyene kadar gizli
        "needs_review": stale and bool(f.is_manual),  # belge değişti, yönetici bakmalı
        "edited_at": f.edited_at,
        "updated_at": f.updated_at,
        "last_asked_at": f.last_asked_at,
    }


def _faq_response(db: Session, item: FaqItem) -> dict:
    active_doc_ids, template_paths, fingerprint = current_state(db)
    return _faq_dict(item, is_stale(item, active_doc_ids, template_paths, fingerprint))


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


# ------------------------------------------------------------------ özet


@router.get("/summary")
def summary(db: DbSession, days: int = Query(14, ge=1, le=90)):
    """Genel sayılar ve son günlerin günlük soru dağılımı."""
    data = report_service.summary(db, days)
    data["last_nightly_run"] = _run_dict(data["last_nightly_run"])
    data["nightly_running"] = is_nightly_running()
    data["feedback_unread"] = feedback_service.unread_count(db)
    return data


# -------------------------------------------------------- geri bildirimler


def _feedback_dict(f: AnswerFeedback) -> dict:
    return {
        "id": f.id,
        "rating": f.rating,
        "reason": f.reason,
        "reason_label": feedback_service.REASON_LABELS.get(str(f.reason)) if f.reason else None,
        "comment": f.comment,
        "question": f.question,
        "answer": f.answer,
        "created_at": f.created_at,
        "read_at": f.read_at,
        "notified_at": f.notified_at,
    }


@router.get("/feedback")
def feedback_list(db: DbSession, unread: bool = False, limit: int = Query(100, ge=1, le=500)):
    """Hata bildirimleri ve genel geri bildirimler, en yeniden eskiye."""
    return [_feedback_dict(f) for f in feedback_service.list_feedback(db, unread, limit)]


def _get_feedback(db: Session, feedback_id: int) -> AnswerFeedback:
    item = db.get(AnswerFeedback, feedback_id)
    if item is None or item.rating not in feedback_service.NOTIFIED_RATINGS:
        raise HTTPException(status_code=404, detail="Geri bildirim bulunamadı.")
    return item


@router.post("/feedback/read-all")
def feedback_read_all(db: DbSession):
    return {"updated": feedback_service.mark_all_read(db)}


@router.post("/feedback/{feedback_id}/read")
def feedback_read(feedback_id: int, db: DbSession, read: bool = True):
    """Okundu işaretler (read=false: okunmadı yapar)."""
    item = _get_feedback(db, feedback_id)
    item.read_at = datetime.utcnow() if read else None
    db.commit()
    return _feedback_dict(item)


@router.delete("/feedback/{feedback_id}")
def feedback_delete(feedback_id: int, user: CurrentAdmin, db: DbSession):
    db.delete(_get_feedback(db, feedback_id))
    audit.record(db, user, "Geri bildirim sildi", f"geri bildirim #{feedback_id}")
    db.commit()
    return {"detail": "Geri bildirim silindi."}


# --------------------------------------------------- soru-cevap kayıtları


@router.get("/questions")
def questions(
    db: DbSession,
    days: int = Query(30, ge=1, le=3650),
    status: str = Query("all", pattern="^(all|answered|unanswered)$"),
    faq: str = Query("all", pattern="^(all|listed|hidden|awaiting|none)$"),
    search: str = Query("", max_length=200),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Sorulan sorular ve botun verdiği cevaplar (en yeni üstte), denetim için.

    Kayıtlar değiştirilmez: botun o gün ne söylediğinin kaydıdır. Yanlış bir
    cevap, sorunun bağlı olduğu SSS başlığında düzeltilir (faq_id); her kayıtla
    birlikte o başlığın durumu ve (cevaplanamadıysa) danışmana iletilme durumu döner.
    """
    total, logs = report_service.find_question_logs(
        db, days=days, status=status, faq=faq, search=search, limit=limit, offset=offset
    )
    faqs = report_service.faqs_by_id(db, {log.faq_id for log in logs if log.faq_id is not None})
    forwards = report_service.forwards_by_question(
        db, {str(log.question) for log in logs if not log.is_answered}
    )
    active_doc_ids, template_paths, fingerprint = current_state(db)

    def faq_info(faq_id: int | None) -> dict | None:
        f = faqs.get(faq_id) if faq_id is not None else None
        if f is None:
            return None
        return _faq_dict(f, is_stale(f, active_doc_ids, template_paths, fingerprint))

    def forward_info(log: QuestionLog) -> dict | None:
        fw = forwards.get(str(log.question))
        return {"status": fw.status, "answer_channel": fw.answer_channel} if fw else None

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
                "forward": forward_info(log),
            }
            for log in logs
        ],
    }


def _clean_text(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    if not value.strip():
        raise HTTPException(status_code=422, detail=f"{label} boş olamaz.")
    return value.strip()


def _apply_faq_update(db: Session, item: FaqItem, payload: FaqUpdate, created: bool = False) -> None:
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
        item.awaiting_approval = False  # yönetici kararını verdi


def _faq_action(payload: FaqUpdate) -> str:
    done = []
    if payload.question is not None:
        done.append("sorusunu düzenledi")
    if payload.answer is not None:
        done.append("cevabını düzenledi")
    if payload.is_approved is not None:
        done.append("gösterdi" if payload.is_approved else "gizledi")
    return "SSS başlığını " + " ve ".join(done) if done else "SSS başlığını açtı"


def _get_log(db: Session, log_id: int) -> QuestionLog:
    log = db.get(QuestionLog, log_id)
    if log is None:
        raise HTTPException(status_code=404, detail="Soru kaydı bulunamadı.")
    return log


@router.post("/questions/{log_id}/faq")
def update_question_faq(log_id: int, payload: FaqUpdate, user: CurrentAdmin, db: DbSession):
    """Sorunun SSS başlığını düzenler veya gizler/gösterir.

    Soru henüz bir başlığa bağlı değilse önce bu sorudan bir başlık açılır
    (neredeyse aynı soru zaten başlıksa ona bağlanır). Böylece yönetici her
    soruyu, gece görevini beklemeden düzeltebilir veya gizleyebilir.
    """
    log = _get_log(db, log_id)
    _clean_text(payload.answer, "Cevap")  # boş metinle başlık açılmasın
    _clean_text(payload.question, "Soru")
    created = log.faq_id is None
    item = faq_for_log(db, log)
    _apply_faq_update(db, item, payload, created)
    audit.record(db, user, _faq_action(payload), f"SSS #{item.id}, soru #{log_id}")
    db.commit()
    return _faq_response(db, item)


@router.delete("/questions/{log_id}")
def delete_question(log_id: int, user: CurrentAdmin, db: DbSession):
    """Soru kaydını kalıcı olarak siler (isim gibi kişisel veri içeren kayıtlar için).
    Aynı metni taşıyan geri bildirimler ve kapanmış iletilen sorular da silinir.
    Kalan SSS başlığını döndürür (yoksa faq: null)."""
    log = _get_log(db, log_id)
    question = str(log.question)
    item = delete_question_log(db, log)
    copies_deleted, pending_copies = report_service.delete_question_copies(db, question)
    audit.record(db, user, "Soru kaydı sildi", f"soru #{log_id}")
    db.commit()
    return {
        "faq": _faq_response(db, item) if item is not None else None,
        "copies_deleted": copies_deleted,
        "pending_copies": pending_copies,
    }


# ------------------------------------------------------------------- SSS


def _get_faq(db: Session, faq_id: int) -> FaqItem:
    item = db.get(FaqItem, faq_id)
    if item is None:
        raise HTTPException(status_code=404, detail="SSS başlığı bulunamadı.")
    return item


@router.patch("/faq/{faq_id}")
def update_faq(faq_id: int, payload: FaqUpdate, user: CurrentAdmin, db: DbSession):
    """SSS başlığını gizler/gösterir; sorusunu veya cevabını (yönetici cevabı) değiştirir."""
    item = _get_faq(db, faq_id)
    _apply_faq_update(db, item, payload)
    audit.record(db, user, _faq_action(payload), f"SSS #{faq_id}")
    db.commit()
    return _faq_response(db, item)


@router.post("/faq/{faq_id}/restore-bot-answer")
def restore_faq_bot_answer(faq_id: int, user: CurrentAdmin, db: DbSession):
    """Yöneticinin cevabını kaldırır, cevabı güncel belgelerden yeniden üretir."""
    item = _get_faq(db, faq_id)
    if not item.is_manual:
        raise HTTPException(status_code=409, detail="Bu başlığın cevabı zaten botun cevabı.")
    if not restore_bot_answer(db, item):
        raise HTTPException(
            status_code=422,
            detail="Bot güncel belgelerle bu soruya cevap üretemedi; yönetici cevabı korundu.",
        )
    audit.record(db, user, "SSS'de botun cevabına döndü", f"SSS #{faq_id}")
    db.commit()
    return _faq_response(db, item)


# ---------------------------------------------- danışmana iletilen sorular


def _get_forward(db: Session, forward_id: int) -> ForwardedQuestion:
    item = db.get(ForwardedQuestion, forward_id)
    if item is None:
        raise HTTPException(status_code=404, detail="İletilen soru bulunamadı.")
    return item


def _require_pending(item: ForwardedQuestion) -> None:
    if item.status != STATUS_PENDING:
        raise HTTPException(status_code=409, detail="Bu soru zaten cevaplanmış veya kapatılmış.")


@router.get("/forwarded")
def forwarded_questions(
    db: DbSession,
    status: str = Query(STATUS_PENDING),
    limit: int = Query(100, ge=1, le=500),
):
    """Öğrencilerin İME danışmanına ilettiği sorular."""
    if status not in FORWARD_STATUSES:
        raise HTTPException(status_code=422, detail="Bilinmeyen durum.")
    return [_forward_dict(f) for f in report_service.find_forwarded(db, status, limit)]


@router.post("/forwarded/{forward_id}/answer")
def answer_forwarded(forward_id: int, payload: ForwardAnswer, user: CurrentAdmin, db: DbSession):
    """Soruyu cevaplar: SSS'de yayımlar veya yalnızca öğrenciye e-postayla gönderir."""
    item = _get_forward(db, forward_id)
    _require_pending(item)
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
            ) from None
        except EmailNotConfigured:
            raise HTTPException(
                status_code=503,
                detail="E-posta ayarları (SMTP) tanımlı değil; cevap gönderilmedi.",
            ) from None
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"E-posta gönderilemedi; cevap kaydedilmedi. ({describe_error(exc)})",
            ) from exc
    action = "Soruyu SSS'de cevapladı" if payload.channel == CHANNEL_FAQ else "Soruyu e-postayla cevapladı"
    audit.record(db, user, action, f"iletilen soru #{forward_id}")
    db.commit()
    return _forward_dict(item)


@router.delete("/forwarded/{forward_id}")
def delete_forwarded(forward_id: int, user: CurrentAdmin, db: DbSession):
    """İletilen soruyu siler. SSS'de yayımlanmış cevabı varsa o kalır (SSS'den
    kaldırmak için Soru-Cevap Kayıtları'nda gizlenir)."""
    delete_forward(db, _get_forward(db, forward_id))
    audit.record(db, user, "İletilen soruyu sildi", f"iletilen soru #{forward_id}")
    db.commit()
    return {"deleted": forward_id}


@router.post("/forwarded/{forward_id}/resend-email")
def resend_forwarded_email(forward_id: int, user: CurrentAdmin, db: DbSession):
    """Gönderilemeyen cevap e-postasını yeniden dener."""
    item = _get_forward(db, forward_id)
    answer = item.answer or (item.faq_item.answer if item.faq_item is not None else None)
    if item.status != STATUS_ANSWERED or not item.email or not answer:
        raise HTTPException(status_code=409, detail="Gönderilecek bekleyen bir e-posta yok.")
    notify_student(item, str(answer))
    audit.record(db, user, "Cevap e-postasını yeniden gönderdi", f"iletilen soru #{forward_id}")
    db.commit()
    return _forward_dict(item)


@router.post("/forwarded/{forward_id}/close")
def close_forwarded(forward_id: int, user: CurrentAdmin, db: DbSession):
    """Soruyu cevaplamadan kapatır; öğrencinin e-posta adresi silinir."""
    item = _get_forward(db, forward_id)
    _require_pending(item)
    close_forward(item)
    audit.record(db, user, "İletilen soruyu kapattı", f"iletilen soru #{forward_id}")
    db.commit()
    return _forward_dict(item)


# ------------------------------------------------------------ gece görevi


@router.get("/nightly-runs")
def nightly_runs(db: DbSession, limit: int = Query(20, ge=1, le=100)):
    return [_run_dict(r) for r in report_service.nightly_runs(db, limit)]


@router.post("/nightly/run", status_code=202)
def trigger_nightly(background_tasks: BackgroundTasks, user: CurrentAdmin, db: DbSession):
    """Gece görevini hemen (arka planda) başlatır."""
    if is_nightly_running():
        raise HTTPException(status_code=409, detail="Gece görevi zaten çalışıyor.")
    audit.record(db, user, "Gece görevini başlattı")
    db.commit()
    background_tasks.add_task(run_in_background)
    return {"status": "başlatıldı"}


# ---------------------------------------------------------- işlem geçmişi


@router.get("/audit")
def audit_log(db: DbSession, limit: int = Query(20, ge=1, le=200), offset: int = Query(0, ge=0)):
    """Yöneticilerin yaptığı işlemler, en yeniden eskiye."""
    total, rows = audit.list_entries(db, limit, offset)
    return {
        "total": total,
        "items": [
            {"id": r.id, "created_at": r.created_at, "user": r.user_name, "action": r.action, "target": r.target}
            for r in rows
        ],
    }
