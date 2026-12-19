"""Öğrenci geri bildirimleri: cevapta hata bildirimi ve asistan hakkında genel görüş.

Kaydedilen her geri bildirim yönetici panelinde okunmamış bildirim olarak görünür ve
ALERT_EMAIL_TO adresine e-postayla bildirilir. E-postalar danışman bildirimleriyle aynı
saatlerde (ADVISOR_NOTIFY_START_HOUR-END_HOUR) gider; saat dışında gelenler saat
başlayınca tek e-postada toplu gider (forward_service.advisor_notify_loop).
"""

import logging
import os
import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core import config
from app.core.database import SessionLocal
from app.core.mailer import EmailNotConfigured, describe_error, send_email
from app.models.document import AnswerFeedback
from app.services.forward_service import in_notify_hours

logger = logging.getLogger(__name__)

RATING_ERROR = "hata"
RATING_GENERAL = "genel"
NOTIFIED_RATINGS = (RATING_ERROR, RATING_GENERAL)

REASON_LABELS = {
    "yanlis": "Bilgi yanlış",
    "eksik": "Eksik",
    "guncel_degil": "Güncel değil",
    "anlasilmadi": "Anlaşılmadı",
}

_notify_lock = threading.Lock()


def _local_time(utc: datetime | None) -> str:
    """Veritabanındaki UTC zamanı Türkiye saatiyle yazar."""
    if utc is None:
        return ""
    local = utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(config.APP_TIMEZONE))
    return f"{local:%d.%m.%Y %H:%M}"


def _feedback_block(index: int | None, f: AnswerFeedback) -> str:
    head = f"{index}. " if index else ""
    when = _local_time(f.created_at)
    if f.rating == RATING_ERROR:
        lines = [f"{head}Hata bildirimi · {when}"]
        if f.reason:
            lines.append(f"Neden: {REASON_LABELS.get(str(f.reason), f.reason)}")
        if f.comment:
            lines.append(f"Öğrencinin açıklaması: {f.comment}")
        lines.append(f"Soru: {f.question or '—'}")
        lines.append(f"Botun cevabı:\n{f.answer or '—'}")
    else:
        lines = [f"{head}Genel geri bildirim · {when}", f"{f.comment or '—'}"]
    return "\n".join(lines)


def feedback_email(items: list[AnswerFeedback], admin_url: str | None) -> tuple[str, str]:
    """(konu, metin)"""
    errors = sum(1 for f in items if f.rating == RATING_ERROR)
    general = len(items) - errors
    parts = []
    if errors:
        parts.append("hata bildirimi" if errors == 1 else f"{errors} hata bildirimi")
    if general:
        parts.append("geri bildirim" if general == 1 else f"{general} geri bildirim")
    subject = "İME Asistanı: yeni " + " ve ".join(parts)
    numbered = len(items) > 1
    blocks = "\n\n".join(_feedback_block(i if numbered else None, f) for i, f in enumerate(items, 1))
    where = f"Yönetici paneli: {admin_url}\n\n" if admin_url else ""
    body = (
        "Merhaba,\n\n"
        + (
            "Bir öğrenci İME Asistanı için aşağıdaki geri bildirimi gönderdi.\n\n"
            if len(items) == 1
            else "Öğrenciler İME Asistanı için aşağıdaki geri bildirimleri gönderdi.\n\n"
        )
        + f"{blocks}\n\n"
        "Geri bildirimler yönetici panelinde \"Geri Bildirimler\" bölümünde de görünür.\n"
        f"{where}"
        "Bu e-posta otomatik olarak gönderilmiştir."
    )
    return subject, body


def notify_feedback_pending(admin_url: str | None = None, now: datetime | None = None) -> int:
    """Henüz bildirilmemiş geri bildirimleri ALERT_EMAIL_TO adresine tek e-postada
    bildirir; yalnızca bildirim saatlerinde çalışır. Bildirilen sayıyı döndürür.

    Adres/SMTP ayarı yoksa veya gönderim başarısız olursa geri bildirimler işaretlenmez
    ve sonraki kontrolde yeniden denenir. Panelde görünmeleri bundan etkilenmez."""
    to = os.getenv("ALERT_EMAIL_TO", "").strip()
    if not to or not in_notify_hours(now):
        return 0
    admin_url = admin_url or (f"{config.PUBLIC_BASE_URL}/admin" if config.PUBLIC_BASE_URL else None)
    with _notify_lock:  # İstek ve zamanlayıcı aynı anda çalışırsa iki kez gitmesin
        db = SessionLocal()
        try:
            items = (
                db.query(AnswerFeedback)
                .filter(
                    AnswerFeedback.rating.in_(NOTIFIED_RATINGS),
                    AnswerFeedback.notified_at.is_(None),
                )
                .order_by(AnswerFeedback.created_at.asc())
                .all()
            )
            if not items:
                return 0
            subject, body = feedback_email(items, admin_url)
            try:
                send_email(to, subject, body)
            except EmailNotConfigured:
                return 0
            except Exception as exc:
                logger.error("Geri bildirim e-postası gönderilemedi: %s", describe_error(exc))
                return 0
            sent_at = datetime.utcnow()
            for item in items:
                item.notified_at = sent_at
            db.commit()
            return len(items)
        finally:
            db.close()


# ------------------------------------------------------------------ yönetici


def unread_count(db: Session) -> int:
    return (
        db.query(AnswerFeedback)
        .filter(AnswerFeedback.rating.in_(NOTIFIED_RATINGS), AnswerFeedback.read_at.is_(None))
        .count()
    )


def list_feedback(db: Session, only_unread: bool = False, limit: int = 100) -> list[AnswerFeedback]:
    q = db.query(AnswerFeedback).filter(AnswerFeedback.rating.in_(NOTIFIED_RATINGS))
    if only_unread:
        q = q.filter(AnswerFeedback.read_at.is_(None))
    return q.order_by(AnswerFeedback.created_at.desc()).limit(limit).all()


def mark_all_read(db: Session) -> int:
    now = datetime.utcnow()
    count = (
        db.query(AnswerFeedback)
        .filter(AnswerFeedback.rating.in_(NOTIFIED_RATINGS), AnswerFeedback.read_at.is_(None))
        .update({AnswerFeedback.read_at: now}, synchronize_session=False)
    )
    db.commit()
    return count
