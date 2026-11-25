from sqlalchemy import text
from app.core.database import engine, Base
from app.models import document  # Modellerin Base'e kaydolması için gerekli


def create_tables():
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
    Base.metadata.create_all(bind=engine)
    print("Veritabanı tabloları başarıyla oluşturuldu.")


if __name__ == "__main__":
    create_tables()
