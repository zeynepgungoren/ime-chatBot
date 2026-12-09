from app.core.database import Base, engine
from app.models import document  # noqa: F401  # Modellerin Base'e kaydolması için gerekli
from sqlalchemy import text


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
            text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS published_at DATE")
        )
        conn.execute(
            text(
                "ALTER TABLE forwarded_questions "
                "ADD COLUMN IF NOT EXISTS answer TEXT, "
                "ADD COLUMN IF NOT EXISTS answer_channel VARCHAR(10)"
            )
        )
    print("Veritabanı tabloları başarıyla oluşturuldu.")


if __name__ == "__main__":
    create_tables()
