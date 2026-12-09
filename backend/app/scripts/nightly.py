"""Gece bakım görevini elle çalıştırır (belgeleri günceller, SSS'yi yeniden derler).

API çalışırken görev her gece kendiliğinden çalışır (app.main içindeki zamanlayıcı).
Kullanım (backend klasöründen):  python -m app.scripts.nightly
"""

import logging

from app.services.nightly_service import run_nightly

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for step_name, result in run_nightly(trigger="elle").items():
        print(f"{step_name}: {result}")
