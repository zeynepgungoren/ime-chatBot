"""Tabloları oluşturur ve sonradan eklenen sütunları ekler (tekrar çalıştırılabilir).

Kullanım (backend klasöründen):  python -m app.scripts.init_db
"""

from sqlalchemy import text

from app.core.database import Base, engine
from app.models import document  # noqa: F401  # Modellerin Base'e kaydolması için gerekli


def create_tables():
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
    Base.metadata.create_all(bind=engine)

    # create_all var olan tabloları değiştirmez; sonradan eklenen sütunlar burada
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE faq_items "
                "ADD COLUMN IF NOT EXISTS ask_count INTEGER NOT NULL DEFAULT 1"
            )
        )
        conn.execute(
            text("ALTER TABLE faq_items ALTER COLUMN reference_article TYPE TEXT")
        )
        conn.execute(
            text(
                "ALTER TABLE faq_items "
                "ADD COLUMN IF NOT EXISTS source_document_ids INTEGER[], "
                "ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP, "
                "ADD COLUMN IF NOT EXISTS last_asked_at TIMESTAMP"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE faq_items "
                "ADD COLUMN IF NOT EXISTS is_manual BOOLEAN NOT NULL DEFAULT FALSE, "
                "ADD COLUMN IF NOT EXISTS edited_at TIMESTAMP"
            )
        )
        conn.execute(
            text("ALTER TABLE faq_items ADD COLUMN IF NOT EXISTS kb_fingerprint VARCHAR(64)")
        )
        conn.execute(
            text(
                "ALTER TABLE faq_items "
                "ADD COLUMN IF NOT EXISTS awaiting_approval BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )
        conn.execute(
            text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS published_at DATE")
        )
        # Hiç doldurulmayan eski sütun
        conn.execute(text("ALTER TABLE document_chunks DROP COLUMN IF EXISTS topic"))
        conn.execute(
            text(
                "ALTER TABLE forwarded_questions "
                "ADD COLUMN IF NOT EXISTS answer TEXT, "
                "ADD COLUMN IF NOT EXISTS answer_channel VARCHAR(10), "
                "ADD COLUMN IF NOT EXISTS advisor_notified_at TIMESTAMP"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE admin_users "
                "ADD COLUMN IF NOT EXISTS totp_secret VARCHAR(64), "
                "ADD COLUMN IF NOT EXISTS totp_enabled BOOLEAN NOT NULL DEFAULT FALSE, "
                "ADD COLUMN IF NOT EXISTS totp_last_step INTEGER, "
                "ADD COLUMN IF NOT EXISTS recovery_codes TEXT"
            )
        )
        feedback_had_notified = conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'answer_feedback' AND column_name = 'notified_at'"
            )
        ).first()
        conn.execute(
            text(
                "ALTER TABLE answer_feedback "
                "ADD COLUMN IF NOT EXISTS read_at TIMESTAMP, "
                "ADD COLUMN IF NOT EXISTS notified_at TIMESTAMP"
            )
        )
        if not feedback_had_notified:
            # Bildirimler eklenmeden önceki geri bildirimler toplu e-postayla gönderilmesin
            # ve panelde okunmamış görünmesin (yalnızca sütunlar ilk eklendiğinde)
            conn.execute(
                text("UPDATE answer_feedback SET notified_at = created_at, read_at = created_at")
            )
    print("Veritabanı tabloları başarıyla oluşturuldu.")


if __name__ == "__main__":
    create_tables()
