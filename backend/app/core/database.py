from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core import config

DATABASE_URL = (
    f"postgresql+psycopg://{config.POSTGRES_USER}:{config.POSTGRES_PASSWORD}"
    f"@{config.POSTGRES_HOST}:{config.POSTGRES_PORT}/{config.POSTGRES_DB}"
)

# Veritabanı kapalıyken istekler uzun süre takılmasın: bağlantı kurma 5 sn'de
# vazgeçer ve OperationalError olur (app.main bunu 503 mesajına çevirir).
# pool_pre_ping: veritabanı yeniden başladıktan sonra havuzdaki kopuk
# bağlantılar kullanılmadan önce fark edilip yenilenir.
DB_CONNECT_TIMEOUT_SECONDS = 5

engine = create_engine(
    DATABASE_URL,
    echo=False,
    # Hata metnine sorgudaki değerler (e-posta, soru metni) yazılmasın: loglara düşer
    hide_parameters=True,
    pool_pre_ping=True,
    pool_timeout=DB_CONNECT_TIMEOUT_SECONDS,
    connect_args={"connect_timeout": DB_CONNECT_TIMEOUT_SECONDS},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI bağımlılığı: istek başına bir veritabanı oturumu."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
