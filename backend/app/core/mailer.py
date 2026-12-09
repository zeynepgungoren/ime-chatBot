"""SMTP ile e-posta gönderimi (.env: SMTP_HOST, SMTP_PORT, SMTP_STARTTLS, SMTP_USER,
SMTP_PASSWORD, SMTP_FROM). SMTP_HOST boşsa e-posta gönderilmez.

Kullananlar: gece görevi hata uyarısı ve komisyonun cevapladığı sorunun öğrenciye
bildirilmesi.
"""

import os
import smtplib
from email.message import EmailMessage


class EmailNotConfigured(RuntimeError):
    pass


def smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST"))


def send_email(to: str, subject: str, body: str) -> None:
    """E-postayı gönderir. Ayar yoksa EmailNotConfigured, gönderilemezse SMTP/ağ
    hatası fırlatır (çağıran hatayı kaydeder)."""
    host = os.getenv("SMTP_HOST")
    if not host:
        raise EmailNotConfigured("SMTP_HOST tanımlı değil")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER") or "ime-asistani@localhost"
    msg["To"] = to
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
