"""Gece bakım görevi: belgeleri siteden günceller, ardından SSS'yi yeniden derler.

Sıra önemlidir: önce yönerge ve takvim güncellenir; değişen bir belge varsa SSS
adımı ona dayanan cevapları aynı gece yeniden üretir.

Her çalıştırma nightly_runs tablosuna kaydedilir (yönetici ekranında görünür).
Bir adım hata verirse ve SMTP ayarları tanımlıysa ALERT_EMAIL_TO adresine
e-posta gönderilir.

API çalışırken her gece kendiliğinden çalışır (app.main içindeki zamanlayıcı).
Elle çalıştırmak için:  python -m app.scripts.nightly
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


def send_alert_email(report: dict) -> bool:
    """SMTP ayarlıysa hata raporunu e-postayla gönderir. Gönderildiyse True."""
    host, to = os.getenv("SMTP_HOST"), os.getenv("ALERT_EMAIL_TO")
    if not host or not to:
        return False
    msg = EmailMessage()
    msg["Subject"] = "İME Asistanı: gece görevinde hata"
    msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER") or "ime-asistani@localhost"
    msg["To"] = to
    msg.set_content(
        "Gece görevinin bir veya daha fazla adımı başarısız oldu. Mevcut belgeler ve "
        "SSS korunuyor; ayrıntılar yönetici ekranında (/admin).\n\n"
        + json.dumps(report, ensure_ascii=False, indent=2, default=str)
    )
    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=30) as smtp:
            if os.getenv("SMTP_STARTTLS", "true").lower() != "false":
                smtp.starttls()
            if os.getenv("SMTP_USER"):
                smtp.login(os.environ["SMTP_USER"], os.getenv("SMTP_PASSWORD", ""))
            smtp.send_message(msg)
        return True
    except Exception:
        logger.exception("Uyarı e-postası gönderilemedi")
        return False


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
    _save_run(trigger, started_at, report, has_error)
    if has_error:
        send_alert_email(report)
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
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for step_name, result in run_nightly(trigger="elle").items():
        print(f"{step_name}: {result}")
