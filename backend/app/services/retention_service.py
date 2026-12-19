"""Saklama süresi dolan kayıtların silinmesi (gece görevinin bir adımı)."""

from datetime import datetime, timedelta

from app.core import config
from app.core.database import SessionLocal
from app.models.document import (
    AdminAuditLog,
    AdminSession,
    AdminToken,
    AnswerFeedback,
    ForwardedQuestion,
    QuestionLog,
)
from app.services.forward_service import STATUS_ANSWERED, STATUS_PENDING


def delete_expired_records(now: datetime | None = None) -> dict:
    """Süresi dolan öğrenci kayıtlarını, yönetici işlem kayıtlarını ve kullanılmayan
    oturum/bağlantı kayıtlarını siler. Cevap bekleyen iletilen sorular kalır, yalnızca
    öğrencinin e-postası silinir."""
    now = now or datetime.utcnow()
    stats: dict[str, int] = {}
    db = SessionLocal()

    def purge(name: str, query) -> None:
        stats[name] = query.delete(synchronize_session=False)

    try:
        if config.QUESTION_RETENTION_DAYS > 0:
            limit = now - timedelta(days=config.QUESTION_RETENTION_DAYS)
            purge("soru", db.query(QuestionLog).filter(QuestionLog.created_at < limit))
            purge("geri_bildirim", db.query(AnswerFeedback).filter(AnswerFeedback.created_at < limit))
            purge("iletilen", db.query(ForwardedQuestion).filter(
                ForwardedQuestion.created_at < limit, ForwardedQuestion.status != STATUS_PENDING
            ))
        emails = 0
        for days, status, since in (
            (config.PENDING_EMAIL_RETENTION_DAYS, STATUS_PENDING, ForwardedQuestion.created_at),
            (config.FAILED_EMAIL_RETENTION_DAYS, STATUS_ANSWERED, ForwardedQuestion.answered_at),
        ):
            if days > 0:
                emails += db.query(ForwardedQuestion).filter(
                    ForwardedQuestion.status == status, ForwardedQuestion.email.isnot(None),
                    since < now - timedelta(days=days),
                ).update(
                    {ForwardedQuestion.email: None,
                     ForwardedQuestion.email_error: "Saklama süresi dolduğu için e-posta adresi silindi."},
                    synchronize_session=False,
                )
        stats["eposta"] = emails
        if config.AUDIT_RETENTION_DAYS > 0:
            limit = now - timedelta(days=config.AUDIT_RETENTION_DAYS)
            purge("islem_kaydi", db.query(AdminAuditLog).filter(AdminAuditLog.created_at < limit))
        db.query(AdminSession).filter(AdminSession.expires_at < now).delete(synchronize_session=False)
        db.query(AdminToken).filter(AdminToken.expires_at < now).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return {f"silinen_{name}": count for name, count in stats.items()}
