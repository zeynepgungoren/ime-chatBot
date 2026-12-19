"""Gece bakım görevi: belgeleri siteden günceller, ardından SSS'yi yeniden derler.

Sıra önemlidir: önce yönerge ve takvim güncellenir; değişen bir belge varsa SSS
adımı ona dayanan cevapları aynı gece yeniden üretir.

Her çalıştırma nightly_runs tablosuna kaydedilir (yönetici ekranında görünür).
Bir adım hata verirse ve SMTP ayarları tanımlıysa ALERT_EMAIL_TO adresine
e-posta gönderilir.

API çalışırken her gece kendiliğinden çalışır (nightly_loop, app.main başlatır).
Elle çalıştırmak için:  python -m app.scripts.nightly
"""

import asyncio
import json
import logging
import os
import re
import threading
import time
from contextlib import suppress
from datetime import datetime, timedelta

from app.core.database import SessionLocal
from app.core.mailer import describe_error, send_email, smtp_configured
from app.models.document import NightlyRun
from app.services.faq_service import rebuild_faq
from app.services.ingest.sss import ingest_sss
from app.services.ingest.takvim import ingest_all
from app.services.ingest.yonerge import ingest_yonerge
from app.services.retention_service import delete_expired_records

logger = logging.getLogger("uvicorn.error")

STEPS = [
    ("saklama_suresi", delete_expired_records),
    ("yonerge", ingest_yonerge),
    ("takvim_ve_sablonlar", ingest_all),
    ("bolum_sss", ingest_sss),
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
    to = os.getenv("ALERT_EMAIL_TO")
    if not smtp_configured() or not to:
        return False
    body = (
        "Gece görevinin bir veya daha fazla adımı başarısız oldu. Mevcut belgeler ve "
        "SSS korunuyor; ayrıntılar yönetici ekranında (/admin).\n\n"
        + json.dumps(report, ensure_ascii=False, indent=2, default=str)
    )
    try:
        send_email(to, "İME Asistanı: gece görevinde hata", body)
        return True
    except Exception as exc:
        logger.error("Uyarı e-postası gönderilemedi: %s", describe_error(exc))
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
            # Groq kota hatası hesap kimliğini içerir; panelde ve e-postada görünmesin
            detail = re.sub(r"\borg_\w+", "org_***", str(exc))
            report[name] = f"hata: {exc.__class__.__name__}: {detail}"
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



def run_in_background() -> None:
    """Yönetici ekranından tetiklenen çalıştırma (zaten çalışıyorsa sessizce atlanır)."""
    with suppress(NightlyAlreadyRunning):
        run_nightly(trigger="elle")


# ------------------------------------------------------------ zamanlayıcı


def _seconds_until(hour: int) -> float:
    now = datetime.now()
    next_run = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if next_run <= now:
        next_run += timedelta(days=1)
    return (next_run - now).total_seconds()


async def nightly_loop(hour: int) -> None:
    """Her gün belirtilen saatte (yerel saat) görevi çalıştırır."""
    while True:
        await asyncio.sleep(_seconds_until(hour))
        try:
            report = await asyncio.to_thread(run_nightly)
            logger.info("Gece görevi tamamlandı: %s", report)
        except NightlyAlreadyRunning:
            logger.info("Gece görevi zaten (elle) çalışıyor, bu tur atlandı")
        except Exception:
            logger.exception("Gece görevi başarısız")
