import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# Kök dizindeki .env dosyasını yükle
env_path = Path(__file__).resolve().parents[3] / ".env"
load_dotenv(dotenv_path=env_path)

POSTGRES_USER = os.getenv("POSTGRES_USER", "ime")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "degistir_beni")
POSTGRES_DB = os.getenv("POSTGRES_DB", "ime_db")
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")

DATABASE_URL = (
    f"postgresql+psycopg://{POSTGRES_USER}:{POSTGRES_PASSWORD}"
    f"@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
)

# Veritabanı kapalıyken istekler uzun süre takılmasın: bağlantı kurma 5 sn'de
# vazgeçer ve OperationalError olur (main.py bunu 503 mesajına çevirir).
# pool_pre_ping: veritabanı yeniden başladıktan sonra havuzdaki kopuk
# bağlantılar kullanılmadan önce fark edilip yenilenir.
DB_CONNECT_TIMEOUT_SECONDS = 5

engine = create_engine(
    DATABASE_URL,
    echo=False,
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
