"""Botun cevaplayamadığı soruların İME danışmanına iletilmesi.

Akış:
1. /chat cevabı "hüküm bulunmamaktadır" ise sunucu, sorunun kendisine bağlı imzalı
   bir anahtar (forward token) döndürür; arayüz öğrenciye "danışmana iletilsin mi?"
   diye sorar.
2. Evet denirse /chat/forward soruyu anahtarla doğrular ve e-posta istemeden
   forwarded_questions'a "bekliyor" olarak kaydeder; danışmana (ALERT_EMAIL_TO)
   bildirim gider. Anahtar, yalnızca botun gerçekten cevaplayamadığı soruların
   iletilebilmesini sağlar (API ile rastgele metin gönderilemez). Öğrenci isterse
   /chat/forward/{id}/email ile sonradan e-posta bırakır (kayda bağlı ikinci anahtarla).
3. Yönetici panelde iki şekilde cevaplar:
   - SSS'de yayımla: cevap konusuna göre kategorisiyle SSS'ye eklenir (gece görevi
     ezmez); öğrenci e-posta bıraktıysa ona da bildirilir.
   - E-postayla cevapla: kişisel cevap yalnızca öğrenciye gider; saklanmaz ve bot
     tarafından kullanılmaz.
4. SSS'de yayımlanan cevap, aynı soru yeniden sorulduğunda bağlama eklenir
   (rag_service.find_commission_answers); bot "hüküm yok" demez.
"""

import hashlib
import hmac
import logging
import os
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.mailer import EmailNotConfigured, send_email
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


def _token_key() -> bytes | None:
    admin_token = os.getenv("ADMIN_TOKEN", "")
    if not admin_token:
        return None  # Yönetici ekranı kapalıysa soruyu cevaplayacak kimse yok
    return hashlib.sha256(f"ime-forward:{admin_token}".encode()).digest()


def forward_token(question: str) -> str | None:
    """Sorunun iletilebilmesi için imzalı anahtar; yönetici ekranı kapalıysa None."""
    key = _token_key()
    if key is None:
        return None
    return hmac.new(key, question.encode(), hashlib.sha256).hexdigest()


def verify_forward_token(question: str, token: str) -> bool:
    expected = forward_token(question)
    return expected is not None and hmac.compare_digest(expected, token)


def email_token(forward_id: int) -> str | None:
    """İletilen kayda sonradan e-posta eklenebilmesi için kayda bağlı anahtar."""
    return forward_token(f"forward-email:{forward_id}")


def verify_email_token(forward_id: int, token: str) -> bool:
    return verify_forward_token(f"forward-email:{forward_id}", token)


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


def notify_advisor(question: str, admin_url: str | None = None) -> bool:
    """Yeni iletilen soruyu ALERT_EMAIL_TO adresine bildirir. Adres veya SMTP ayarı
    yoksa sessizce atlar; gönderim hatası soruyu iletmeyi engellemez (yalnızca
    kaydedilir). Gönderildiyse True."""
    to = os.getenv("ALERT_EMAIL_TO", "").strip()
    if not to:
        return False
    where = f"Yönetici paneli: {admin_url}\n\n" if admin_url else ""
    body = (
        "Merhaba,\n\n"
        "Bir öğrenci, İME Asistanı'nın cevaplayamadığı bir soruyu size iletti.\n\n"
        f"Soru:\n{mask_personal_data(question)}\n\n"
        "Cevaplamak için yönetici panelinde \"Cevap Bekleyen Sorular\" bölümüne bakın.\n"
        f"{where}"
        "Bu e-posta otomatik olarak gönderilmiştir."
    )
    try:
        send_email(to, "İME Asistanı: cevap bekleyen yeni soru", body)
        return True
    except EmailNotConfigured:
        return False
    except Exception:
        logger.exception("Danışmana yeni soru bildirimi gönderilemedi")
        return False


def attach_email(db: Session, item: ForwardedQuestion, email: str) -> ForwardedQuestion:
    """E-postasız iletilmiş soruya öğrencinin e-postasını ekler. Kayıtta başka bir
    öğrencinin adresi varsa (aynı soru e-postasız birleşmişti) ayrı kayıt açılır."""
    if item.email in (None, email):
        item.email = email
        return item
    return create_forward(db, str(item.question), email)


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
        "Bu e-posta otomatik olarak gönderilmiştir; lütfen yanıtlamayınız."
    )


def notify_student(item: ForwardedQuestion, answer: str) -> None:
    """Cevabı öğrenciye e-postayla gönderir. Başarılıysa e-posta adresi silinir
    (yalnızca bildirim için tutuluyordu); başarısızsa hata kaydedilir, adres
    yeniden denemek için saklanır."""
    if not item.email:
        return
    try:
        send_email(str(item.email), "İME Asistanı: sorunuz cevaplandı",
                   answer_email_body(str(item.question), answer))
    except EmailNotConfigured:
        item.email_error = "E-posta ayarları (SMTP) tanımlı değil."
        return
    except Exception as exc:
        logger.exception("Cevap e-postası gönderilemedi (soru %s)", item.id)
        item.email_error = f"{exc.__class__.__name__}: {exc}"[:500]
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
               answer_email_body(str(item.question), answer, published=False))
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
