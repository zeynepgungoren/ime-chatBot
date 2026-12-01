"""Gece bakım görevi: belgeleri siteden günceller, ardından SSS'yi yeniden derler.

Sıra önemlidir: önce yönerge ve takvim güncellenir; değişen bir belge varsa SSS
adımı ona dayanan cevapları aynı gece yeniden üretir.

Her çalıştırma nightly_runs tablosuna kaydedilir (yönetici ekranında görünür).
Bir adım hata verirse ve SMTP ayarları tanımlıysa ALERT_EMAIL_TO adresine
e-posta gönderilir.

API çalışırken her gece kendiliğinden çalışır (app.main içindeki zamanlayıcı).
Elle çalıştırmak için:  python -m app.scripts.nightly
E-posta ayarlarını denemek için:  python -m app.scripts.nightly --test-email
"""

import json
import logging
import os
import smtplib
import threading
import time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from app.core.database import SessionLocal
from app.models.document import NightlyRun
from app.scripts.ingest import ingest_yonerge
from app.scripts.ingest_takvim_templates import ingest_all
from app.services.faq_service import rebuild_faq

logger = logging.getLogger("uvicorn.error")

STEPS = [
    ("yonerge", ingest_yonerge),
    ("takvim_ve_sablonlar", ingest_all),
    ("sss", rebuild_faq),
]


def report_has_error(report: dict) -> bool:
    """Rapordaki herhangi bir değer (iç içe dahil) 'hata' ile başlıyor mu?"""
    for value in report.values():
        if isinstance(value, dict) and report_has_error(value):
            return True
        if isinstance(value, str) and value.startswith("hata"):
            return True
    return False


def email_alerts_recipient() -> str | None:
    """Uyarı e-postası ayarlıysa alıcı adres(ler)i, değilse None."""
    if os.getenv("SMTP_HOST") and os.getenv("ALERT_EMAIL_TO"):
        return os.environ["ALERT_EMAIL_TO"]
    return None


def send_email(subject: str, body: str) -> None:
    """ALERT_EMAIL_TO adresine e-posta gönderir; başarısız olursa istisna fırlatır.
    Port 465 ise doğrudan SSL, değilse (587) STARTTLS kullanılır."""
    to = email_alerts_recipient()
    if not to:
        raise RuntimeError("E-posta ayarları eksik: .env içinde SMTP_HOST ve ALERT_EMAIL_TO tanımlanmalı.")
    port = int(os.getenv("SMTP_PORT", "587"))
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER") or "ime-asistani@localhost"
    msg["To"] = to
    msg.set_content(body)

    smtp_class = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    with smtp_class(os.environ["SMTP_HOST"], port, timeout=30) as smtp:
        if smtp_class is smtplib.SMTP and os.getenv("SMTP_STARTTLS", "true").lower() != "false":
            smtp.starttls()
        if os.getenv("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(msg)


def send_alert_email(report: dict) -> bool:
    """SMTP ayarlıysa hata raporunu e-postayla gönderir. Gönderildiyse True."""
    if not email_alerts_recipient():
        return False
    try:
        send_email(
            "İME Asistanı: gece görevinde hata",
            "Gece görevinin bir veya daha fazla adımı başarısız oldu. Mevcut belgeler ve "
            "SSS korunuyor; ayrıntılar yönetici ekranında (/admin).\n\n"
            + json.dumps(report, ensure_ascii=False, indent=2, default=str),
        )
        return True
    except Exception:
        logger.exception("Uyarı e-postası gönderilemedi")
        return False


def send_test_email() -> str:
    """Ayarları denemek için test e-postası gönderir; alıcıyı döndürür (hata olursa istisna)."""
    send_email(
        "İME Asistanı: test e-postası",
        "Bu bir test e-postasıdır. Gece görevi bir adımda hata verirse uyarı bu adrese gelecek.",
    )
    return email_alerts_recipient() or ""


_run_lock = threading.Lock()


class NightlyAlreadyRunning(RuntimeError):
    pass


def is_nightly_running() -> bool:
    return _run_lock.locked()


def run_nightly(trigger: str = "zamanlayici") -> dict:
    """Adımları sırayla çalıştırır, raporu kaydeder. Bir adımın hatası diğerlerini
    durdurmaz (ör. site geçici olarak erişilemezse SSS yine de güncellenir).
    Aynı anda yalnızca bir çalıştırma olabilir (zamanlayıcı + elle tetikleme)."""
    if not _run_lock.acquire(blocking=False):
        raise NightlyAlreadyRunning("Gece görevi zaten çalışıyor")
    try:
        return _run_steps(trigger)
    finally:
        _run_lock.release()


def _run_steps(trigger: str) -> dict:
    started_at = datetime.utcnow()
    report: dict = {}
    for name, step in STEPS:
        started = time.monotonic()
        try:
            report[name] = step()
        except Exception as exc:
            logger.exception("Gece görevi adımı başarısız: %s", name)
            report[name] = f"hata: {exc.__class__.__name__}: {exc}"
        logger.info("Gece görevi | %s (%.1f sn): %s", name, time.monotonic() - started, report[name])

    has_error = report_has_error(report)
    if has_error and email_alerts_recipient():
        # Gönderilemediyse bu da rapora yazılsın; yoksa uyarının gelmediği fark edilmez
        sent = send_alert_email(report)
        report["uyari_epostasi"] = "gönderildi" if sent else "gönderilemedi (ayrıntı sunucu kaydında)"
    _save_run(trigger, started_at, report, has_error)
    return report


def _save_run(trigger: str, started_at: datetime, report: dict, has_error: bool) -> None:
    db = SessionLocal()
    try:
        db.add(
            NightlyRun(
                trigger=trigger,
                started_at=started_at,
                finished_at=datetime.utcnow(),
                report=json.dumps(report, ensure_ascii=False, default=str),
                has_error=has_error,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Gece görevi raporu kaydedilemedi")
    finally:
        db.close()


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if "--test-email" in sys.argv:  # python -m app.scripts.nightly --test-email
        print("Test e-postası gönderildi:", send_test_email())
        sys.exit(0)
    for step_name, result in run_nightly(trigger="elle").items():
        print(f"{step_name}: {result}")
