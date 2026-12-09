"""Akademik takvimi ve belge şablonlarını siteden günceller.

Kullanım (backend klasöründen):  python -m app.scripts.ingest_takvim_templates [--force]
"""

import sys

from app.services.ingest.takvim import ingest_all

if __name__ == "__main__":
    ingest_all(force="--force" in sys.argv)
