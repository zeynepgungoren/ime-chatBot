"""SSS listesini soru kayıtlarından günceller.

API çalışırken her gece kendiliğinden çalışır (app.main içindeki zamanlayıcı).
Elle çalıştırmak için:  python -m app.scripts.build_faq
"""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from app.services.faq_service import rebuild_faq  # noqa: E402

if __name__ == "__main__":
    stats = rebuild_faq()
    print(
        f"SSS güncellendi: {stats['processed_logs']} yeni soru işlendi, "
        f"{stats['new_items']} yeni başlık, {stats['refreshed']} cevap yenilendi, "
        f"{stats['removed']} başlık kaldırıldı, "
        f"{stats['needs_review']} yönetici cevabı gözden geçirilmeli."
    )
