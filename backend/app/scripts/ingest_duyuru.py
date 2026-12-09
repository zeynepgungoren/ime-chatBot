"""Soru-cevap biçimindeki bölüm duyurusunu (PDF) bilgi tabanına ekler.

Kullanım (backend klasöründen):
    python -m app.scripts.ingest_duyuru <pdf yolu> --tarih 2026-06-13 [--url <duyuru adresi>] [--force]
"""

import argparse
import sys
from datetime import date
from pathlib import Path

from app.services.ingest.duyuru import ingest_duyuru


def main() -> int:
    parser = argparse.ArgumentParser(description="Soru-cevap biçimindeki bölüm duyurusunu ekler.")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--tarih", required=True, type=date.fromisoformat, help="Yayın tarihi (YYYY-AA-GG)")
    parser.add_argument("--url", default=None, help="Duyurunun web adresi (isteğe bağlı)")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    ingest_duyuru(args.pdf, args.tarih, args.url, args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
