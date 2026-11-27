"""Gece bakım görevi: belgeleri siteden günceller, ardından SSS'yi yeniden derler.

Sıra önemlidir: önce yönerge ve takvim güncellenir; değişen bir belge varsa SSS
adımı ona dayanan cevapları aynı gece yeniden üretir.

API çalışırken her gece kendiliğinden çalışır (app.main içindeki zamanlayıcı).
Elle çalıştırmak için:  python -m app.scripts.nightly
"""

import logging
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from app.scripts.ingest import ingest_yonerge  # noqa: E402
from app.scripts.ingest_takvim_templates import ingest_all  # noqa: E402
from app.services.faq_service import rebuild_faq  # noqa: E402

logger = logging.getLogger("uvicorn.error")


def run_nightly() -> dict:
    """Adımları sırayla çalıştırır. Bir adımın hatası diğerlerini durdurmaz
    (ör. site geçici olarak erişilemezse SSS yine de güncellenir)."""
    report: dict = {}
    steps = [
        ("yonerge", ingest_yonerge),
        ("takvim_ve_sablonlar", ingest_all),
        ("sss", rebuild_faq),
    ]
    for name, step in steps:
        started = time.monotonic()
        try:
            report[name] = step()
        except Exception as exc:
            logger.exception("Gece görevi adımı başarısız: %s", name)
            report[name] = f"hata: {exc.__class__.__name__}: {exc}"
        logger.info("Gece görevi | %s (%.1f sn): %s", name, time.monotonic() - started, report[name])
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for step_name, result in run_nightly().items():
        print(f"{step_name}: {result}")
