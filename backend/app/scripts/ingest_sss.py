"""Bölümün İME sayfasındaki Sıkça Sorulan Sorular (SSS) belgesini siteden günceller.

Kullanım (backend klasöründen):  python -m app.scripts.ingest_sss [--force]
--force: PDF değişmemiş olsa da yeniden parçalar (ayrıştırma kodu değiştiğinde).
"""

import sys

from app.services.ingest.sss import ingest_sss

if __name__ == "__main__":
    print(ingest_sss(force="--force" in sys.argv))
