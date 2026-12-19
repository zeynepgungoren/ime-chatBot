"""Botun cevaplayamadığı soruların İME danışmanına iletilmesi.

Akış:
1. /chat cevabı "hüküm bulunmamaktadır" ise sunucu, sorunun kendisine bağlı imzalı
   bir anahtar (forward token) döndürür; arayüz öğrenciye "danışmana iletilsin mi?"
   diye sorar.
2. Evet denirse arayüz cevabın gönderileceği e-postayı sorar (isteğe bağlı). Öğrenci
   gönderince /chat/forward soruyu anahtarla doğrular, e-postasıyla birlikte
   forwarded_questions'a "bekliyor" olarak kaydeder. Danışmana (ALERT_EMAIL_TO)
   bildirim yalnızca 08:00-17:00 arasında gider; dışında gelenler sabah toplu bildirilir. Anahtar, yalnızca botun gerçekten cevaplayamadığı soruların
   iletilebilmesini sağlar (API ile rastgele metin gönderilemez).
3. Yönetici panelde iki şekilde cevaplar:
   - SSS'de yayımla: cevap konusuna göre kategorisiyle SSS'ye eklenir (gece görevi
     ezmez); öğrenci e-posta bıraktıysa ona da bildirilir.
   - E-postayla cevapla: kişisel cevap yalnızca öğrenciye gider; saklanmaz ve bot
     tarafından kullanılmaz.
4. SSS'de yayımlanan cevap, aynı soru yeniden sorulduğunda bağlama eklenir
   (rag_service.find_commission_answers); bot "hüküm yok" demez.
"""

import asyncio
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core import config
from app.core.database import SessionLocal
from app.core.mailer import EmailNotConfigured, describe_error, send_email
from app.models.document import FaqItem, ForwardedQuestion, QuestionLog
from app.services.faq_service import (
    canonicalize_question,
    categorize,
    mask_personal_data,
)
from app.services.llm import embed_query
from app.services.rag_service import COMMISSION_SOURCE

logger = logging.getLogger(__name__)

STATUS_PENDING = "bekliyor"
STATUS_ANSWERED = "cevaplandi"
STATUS_CLOSED = "kapatildi"

# Cevabın yayın şekli
CHANNEL_FAQ = "sss"  # SSS'de yayımlanır; öğrenci e-posta bıraktıysa ona da bildirilir
CHANNEL_EMAIL = "eposta"  # kişisel cevap: yalnızca öğrenciye e-postayla gider

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def is_valid_email(email: str) -> bool:
    return len(email) <= 254 and _EMAIL_RE.match(email) is not None


# .env'de SECRET_KEY yoksa sunucu her açılışta rastgele bir anahtar kullanır; o zaman
# yeniden başlatmadan önce gösterilen "danışmana ilet" düğmeleri geçersiz olur.
_PROCESS_SECRET = secrets.token_bytes(32)


def _token_key() -> bytes:
    secret = os.getenv("SECRET_KEY", "")
    base = secret.encode() if secret else _PROCESS_SECRET
    return hashlib.sha256(b"ime-forward:" + base).digest()


def forward_token(question: str) -> str | None:
    """Sorunun iletilebilmesi için imzalı anahtar: öğrenci yalnızca botun
    cevaplayamadığı soruyu, metnini değiştirmeden iletebilir."""
    return hmac.new(_token_key(), question.encode(), hashlib.sha256).hexdigest()


def verify_forward_token(question: str, token: str) -> bool:
    expected = forward_token(question)
    return expected is not None and hmac.compare_digest(expected, token)


def create_forward(db: Session, question: str, email: str | None = None) -> ForwardedQuestion:
    """Soruyu "bekliyor" olarak kaydeder; e-posta isteğe bağlıdır. Aynı soru aynı
    e-postayla (veya ikisi de e-postasız) zaten bekliyorsa yeni kayıt açılmaz."""
    masked = mask_personal_data(question)
    email_filter = (
        ForwardedQuestion.email.is_(None) if email is None else ForwardedQuestion.email == email
    )
    existing = (
        db.query(ForwardedQuestion)
        .filter(
            ForwardedQuestion.status == STATUS_PENDING,
            ForwardedQuestion.question == masked,
            email_filter,
        )
        .first()
    )
    if existing is not None:
        return existing
    item = ForwardedQuestion(question=masked, email=email, status=STATUS_PENDING)
    db.add(item)
    db.flush()
    return item


def has_pending(db: Session, question: str) -> bool:
    """Aynı soru zaten cevap bekliyor mu (danışmana yeniden bildirim gitmesin diye)."""
    return (
        db.query(ForwardedQuestion)
        .filter(
            ForwardedQuestion.status == STATUS_PENDING,
            ForwardedQuestion.question == mask_personal_data(question),
        )
        .first()
        is not None
    )


# ------------------------------------------------- danışmana yeni soru bildirimi

# Bildirim döngüsünün kontrol aralığı (saniye): saat 08:00'de en geç bu kadar sonra gider
ADVISOR_NOTIFY_CHECK_SECONDS = 300
_notify_lock = threading.Lock()


def in_notify_hours(now: datetime | None = None) -> bool:
    """Danışmana e-posta gönderilebilecek saatte miyiz (Türkiye saatiyle)?"""
    now = now or datetime.now(ZoneInfo(config.APP_TIMEZONE))
    return config.ADVISOR_NOTIFY_START_HOUR <= now.hour < config.ADVISOR_NOTIFY_END_HOUR


def advisor_email_body(questions: list[str], admin_url: str | None) -> str:
    if len(questions) == 1:
        intro = "Bir öğrenci, İME Asistanı'nın cevaplayamadığı bir soruyu size iletti.\n\n"
        listed = f"Soru:\n{questions[0]}\n\n"
    else:
        intro = f"Öğrenciler, İME Asistanı'nın cevaplayamadığı {len(questions)} soruyu size iletti.\n\n"
        listed = "Sorular:\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1)) + "\n\n"
    where = f"Yönetici paneli: {admin_url}\n\n" if admin_url else ""
    return (
        "Merhaba,\n\n"
        f"{intro}{listed}"
        "Cevaplamak için yönetici panelinde \"Cevap Bekleyen Sorular\" bölümüne bakın.\n"
        f"{where}"
        "Bu e-posta otomatik olarak gönderilmiştir."
    )


def notify_advisor_pending(admin_url: str | None = None, now: datetime | None = None) -> int:
    """Henüz bildirilmemiş bekleyen soruları ALERT_EMAIL_TO adresine tek e-postada
    bildirir; yalnızca bildirim saatlerinde çalışır. Bildirilen soru sayısını döndürür.

    Adres/SMTP ayarı yoksa veya gönderim başarısız olursa sorular işaretlenmez ve bir
    sonraki kontrolde yeniden denenir. Soruların iletilmesi bundan etkilenmez."""
    to = os.getenv("ALERT_EMAIL_TO", "").strip()
    if not to or not in_notify_hours(now):
        return 0
    admin_url = admin_url or (f"{config.PUBLIC_BASE_URL}/admin" if config.PUBLIC_BASE_URL else None)
    # Sohbet isteği ve zamanlayıcı aynı anda çalışırsa aynı soru iki kez bildirilmesin
    with _notify_lock:
        db = SessionLocal()
        try:
            items = (
                db.query(ForwardedQuestion)
                .filter(
                    ForwardedQuestion.status == STATUS_PENDING,
                    ForwardedQuestion.advisor_notified_at.is_(None),
                )
                .order_by(ForwardedQuestion.created_at.asc())
                .all()
            )
            if not items:
                return 0
            questions = list(dict.fromkeys(str(i.question) for i in items))  # sırayı koruyarak tekil
            subject = (
                "İME Asistanı: cevap bekleyen yeni soru"
                if len(questions) == 1
                else f"İME Asistanı: cevap bekleyen {len(questions)} yeni soru"
            )
            try:
                send_email(to, subject, advisor_email_body(questions, admin_url))
            except EmailNotConfigured:
                return 0
            except Exception as exc:
                logger.error("Danışmana yeni soru bildirimi gönderilemedi: %s", describe_error(exc))
                return 0
            sent_at = datetime.utcnow()
            for item in items:
                item.advisor_notified_at = sent_at
            db.commit()
            return len(items)
        finally:
            db.close()


async def advisor_notify_loop() -> None:
    """Bildirim saatlerinde, bekleyen bildirimleri düzenli aralıkla gönderir (gece
    gelen sorular sabah saat başlayınca toplu gider)."""
    # Döngüsel içe aktarmayı önlemek için burada (feedback_service bu modülü kullanır)
    from app.services.feedback_service import notify_feedback_pending

    while True:
        for notify in (notify_advisor_pending, notify_feedback_pending):
            try:
                await asyncio.to_thread(notify)
            except Exception:
                logger.exception("Yönetici bildirimi kontrolü başarısız (%s)", notify.__name__)
        await asyncio.sleep(ADVISOR_NOTIFY_CHECK_SECONDS)


def answer_email_body(question: str, answer: str, published: bool = True) -> str:
    note = (
        "Bu cevap İME Asistanı'nın Sıkça Sorulan Sorular listesinde de yayımlanmıştır.\n\n"
        if published
        else ""
    )
    return (
        "Merhaba,\n\n"
        "İME Asistanı üzerinden İME danışmanına ilettiğiniz soru cevaplandı.\n\n"
        f"Sorunuz:\n{question}\n\n"
        f"Cevap:\n{answer}\n\n"
        f"{note}"
        "Bu e-posta otomatik olarak gönderilmiştir ve yanıtlanamaz; bu adrese yazılan "
        "mesajlar kimseye ulaşmaz. Yeni bir sorunuz varsa İME Asistanı üzerinden sorabilirsiniz."
    )


def notify_student(item: ForwardedQuestion, answer: str) -> None:
    """Cevabı öğrenciye e-postayla gönderir. Başarılıysa e-posta adresi silinir
    (yalnızca bildirim için tutuluyordu); başarısızsa hata kaydedilir, adres
    yeniden denemek için saklanır."""
    if not item.email:
        return
    try:
        send_email(str(item.email), "İME Asistanı: sorunuz cevaplandı",
                   answer_email_body(str(item.question), answer), no_reply=True)
    except EmailNotConfigured:
        item.email_error = "E-posta ayarları (SMTP) tanımlı değil."
        return
    except Exception as exc:
        item.email_error = describe_error(exc)
        logger.error("Cevap e-postası gönderilemedi (soru %s): %s", item.id, item.email_error)
        return
    item.email_sent_at = datetime.utcnow()
    item.email_error = None
    item.email = None


def _clean_question(question: str, answer: str) -> str:
    """Öğrencinin yazdığı soruyu SSS'de gösterilecek düzgün hâle getirir; dil modeli
    yanıt vermezse soru olduğu gibi kalır (cevap yine yayımlanır)."""
    try:
        return canonicalize_question(question, answer)
    except Exception:
        logger.exception("Soru metni düzeltilemedi; olduğu gibi yayımlanıyor")
        return question


def link_question_logs(db: Session, item: ForwardedQuestion, faq: FaqItem) -> int:
    """İletilen soruyu soran kayıtları (aynı metin, henüz başlığı olmayan) danışmanın
    SSS başlığına bağlar ve cevaplanmış sayar; Soru-Cevap Kayıtları'nda soru artık
    "Cevaplanamadı / SSS'de değil" görünmez. Bağlanan kayıt sayısını döndürür.

    Metin eşleşmesi yeterlidir: /chat ve /chat/forward aynı (bağımsız hâle getirilmiş)
    soruyu aynı maskelemeyle kaydeder. Aynı soruyu iletmeden soranlar da bağlanır.
    """
    logs = (
        db.query(QuestionLog)
        .filter(QuestionLog.question == item.question, QuestionLog.faq_id.is_(None))
        .all()
    )
    now = datetime.utcnow()
    for log in logs:
        log.faq_id = faq.id
        log.is_answered = True
        log.clustered_at = log.clustered_at or now  # gece görevi yeniden işlemesin
    return len(logs)


def answer_forward(db: Session, item: ForwardedQuestion, question: str, answer: str) -> FaqItem:
    """Yöneticinin cevabını kaydeder: SSS'ye "İME Komisyonu cevabı" kaynağıyla ekler,
    soruyu cevaplandı yapar ve öğrenciye bildirir.

    question: SSS'de gösterilecek soru metni (yönetici düzeltebilir).
    """
    if question == str(item.question):
        # Yönetici öğrencinin yazdığını olduğu gibi bıraktıysa SSS'ye düzgün hâli girer
        question = _clean_question(question, answer)
    now = datetime.utcnow()
    faq = FaqItem(
        category=categorize(question),
        question=question,
        answer=answer,
        reference_article=COMMISSION_SOURCE,
        question_embedding=embed_query(question),
        ask_count=1,
        is_approved=True,
        is_manual=True,  # gece görevi yeniden üretmez, silmez
        edited_at=now,
        created_at=now,
        updated_at=now,
        last_asked_at=item.created_at,
    )
    db.add(faq)
    db.flush()
    item.faq_id = faq.id
    faq.ask_count = max(1, link_question_logs(db, item, faq))
    item.status = STATUS_ANSWERED
    item.answered_at = now
    item.answer = answer
    item.answer_channel = CHANNEL_FAQ
    notify_student(item, answer)
    return faq


class NoStudentEmail(Exception):
    """Öğrenci e-posta bırakmadığı için cevap e-postayla gönderilemez."""


def answer_by_email(item: ForwardedQuestion, answer: str) -> None:
    """Kişisel cevabı yalnızca öğrenciye e-postayla gönderir; SSS'de yayımlanmaz,
    bot da kullanmaz ve metni saklanmaz (yalnızca e-postayla cevaplandığı kaydedilir).

    Önce gönderilir, sonra kaydedilir: e-posta gidemezse (adres yok, SMTP ayarı yok,
    sunucu hatası) hata yükselir ve soru "bekliyor" olarak kalır; yönetici cevabın
    öğrenciye ulaşmadığını hemen görür.
    """
    if not item.email:
        raise NoStudentEmail
    send_email(str(item.email), "İME Asistanı: sorunuz cevaplandı",
               answer_email_body(str(item.question), answer, published=False),
               no_reply=True)
    now = datetime.utcnow()
    item.status = STATUS_ANSWERED
    item.answered_at = now
    item.answer = None  # kişisel cevap saklanmaz; yalnızca öğrenciye gider
    item.answer_channel = CHANNEL_EMAIL
    item.email_sent_at = now
    item.email_error = None
    item.email = None  # yalnızca bu cevap için tutuluyordu


def close_forward(item: ForwardedQuestion) -> None:
    """Soruyu cevaplamadan kapatır (ör. anlamsız veya tekrar eden soru)."""
    item.status = STATUS_CLOSED
    item.email = None


def delete_forward(db: Session, item: ForwardedQuestion) -> None:
    """İletilen soru kaydını siler. SSS'de yayımlanmış cevabı silmez: SSS başlığı
    öğrencilerin soru kayıtlarına da bağlıdır; SSS'den kaldırmak için gizlenir."""
    db.delete(item)
