"""Yönergeyi siteden günceller.

Kullanım (backend klasöründen):  python -m app.scripts.ingest [--force]
--force: PDF değişmemiş olsa da yeniden parçalar (ayrıştırma kodu değiştiğinde).
"""

import sys

from app.services.ingest.yonerge import ingest_yonerge

if __name__ == "__main__":
    ingest_yonerge(force="--force" in sys.argv)
