"""SMTP ile e-posta gönderimi (.env: SMTP_HOST, SMTP_PORT, SMTP_STARTTLS, SMTP_USER,
SMTP_PASSWORD, SMTP_FROM). SMTP_HOST boşsa e-posta gönderilmez.

Kullananlar: gece görevi hata uyarısı ve komisyonun cevapladığı sorunun öğrenciye
bildirilmesi.
"""

import os
import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr

# Öğrenciye giden cevaplar yanıtlanamaz: "Yanıtla" bu adrese gider. .invalid alan adı
# hiçbir zaman var olmaz (RFC 2606), yanıt hemen geri döner ve kimseye ulaşmaz.
# Gerçek bir no-reply kutusu varsa .env'de SMTP_NO_REPLY_TO ile değiştirilebilir.
DEFAULT_NO_REPLY_TO = "no-reply@ime-asistani.invalid"
NO_REPLY_DISPLAY_NAME = "İME Asistanı (yanıtlamayınız)"


class EmailNotConfigured(RuntimeError):
    pass


def describe_error(exc: Exception) -> str:
    """Gönderim hatasının günlüğe ve veritabanına yazılacak hâli. SMTP hataları alıcının
    adresini içerir (ör. SMTPRecipientsRefused); adresler gizlenir. Aynı nedenle bu
    hatalar logger.exception ile değil, bu metinle kaydedilmelidir."""
    text = re.sub(r"[^\s@<>'\"{}(),;:]+@[^\s@<>'\"{}(),;:]+", "[gizlendi]", str(exc))
    return f"{exc.__class__.__name__}: {text}"[:500]


def smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST"))


def no_reply_address() -> str:
    return os.getenv("SMTP_NO_REPLY_TO") or DEFAULT_NO_REPLY_TO


def send_email(to: str, subject: str, body: str, *, no_reply: bool = False) -> None:
    """E-postayı gönderir. Ayar yoksa EmailNotConfigured, gönderilemezse SMTP/ağ
    hatası fırlatır (çağıran hatayı kaydeder).

    no_reply: öğrenciye giden otomatik e-postalar içindir. Gönderen adı "yanıtlamayınız"
    olur, Reply-To no-reply adresine yönelir (yanıt danışmana/sisteme ulaşmaz), otomatik
    yanıtlar (izin/tatil mesajı) bastırılır ve her e-postanın kendi Message-ID'si olur;
    öğrenci aynı konuşmada sisteme tekrar yazamaz."""
    host = os.getenv("SMTP_HOST")
    if not host:
        raise EmailNotConfigured("SMTP_HOST tanımlı değil")
    msg = EmailMessage()
    msg["Subject"] = subject
    sender = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER") or "ime-asistani@localhost"
    msg["To"] = to
    if no_reply:
        # Gönderen adresi aynı kalır (SMTP sunucusu başka adresle göndermeye izin vermez),
        # yalnızca görünen ad değişir.
        msg["From"] = formataddr((NO_REPLY_DISPLAY_NAME, parseaddr(sender)[1]))
        msg["Reply-To"] = formataddr((NO_REPLY_DISPLAY_NAME, no_reply_address()))
        msg["Auto-Submitted"] = "auto-generated"  # RFC 3834: otomatik yanıt verilmez
        msg["X-Auto-Response-Suppress"] = "All"  # Outlook/Exchange otomatik yanıtları
        msg["Message-ID"] = make_msgid(domain="ime-asistani.invalid")
    else:
        msg["From"] = sender
    msg.set_content(body)
    port = int(os.getenv("SMTP_PORT", "587"))
    # 465: bağlantı baştan SSL'li (çoğu işletme/hosting e-postası); 587: STARTTLS
    if port == 465:
        connection = smtplib.SMTP_SSL(host, port, timeout=30)
    else:
        connection = smtplib.SMTP(host, port, timeout=30)
    with connection as smtp:
        if port != 465 and os.getenv("SMTP_STARTTLS", "true").lower() != "false":
            smtp.starttls()
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(msg)
