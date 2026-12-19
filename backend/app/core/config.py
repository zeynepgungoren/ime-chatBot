"""Uygulama ayarları: kök dizindeki .env bir kez, burada yüklenir.

Ayar okuyan her modül önce bunu içe aktarır (app.core.database de dahil), böylece
API, gece görevi ve komut satırı betikleri aynı ayarlarla çalışır.

SECRET_KEY, SMTP_* ve ALERT_EMAIL_TO gibi değerler çalışma anında os.getenv ile
okunur (testler bunları değiştirebilir); burada yalnızca başlangıçta sabitlenen
ayarlar tutulur.
"""

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[3]
load_dotenv(ROOT_DIR / ".env")


def env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def env_flag(name: str, default: bool = True) -> bool:
    return (os.getenv(name) or ("true" if default else "false")).lower() != "false"


# Veritabanı
POSTGRES_USER = os.getenv("POSTGRES_USER", "ime")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "degistir_beni")
POSTGRES_DB = os.getenv("POSTGRES_DB", "ime_db")
# "localhost" değil: Windows önce IPv6'yı (::1) dener; veritabanı yalnızca 127.0.0.1'de
# dinlediği için her yeni bağlantı 5 sn gecikir
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "127.0.0.1")
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432")

# Gece görevinin (belge güncelleme + SSS) çalıştığı saat (yerel saat);
# NIGHTLY_JOBS_ENABLED=false zamanlayıcıyı kapatır.
NIGHTLY_JOB_HOUR = env_int("NIGHTLY_JOB_HOUR", 3)
NIGHTLY_JOBS_ENABLED = env_flag("NIGHTLY_JOBS_ENABLED")

# IP başına soru sınırı (0 = sınırsız). Groq'un ücretsiz katmanı günde 200 bin token
# veriyor; bir cevap ~5.500 token harcadığı için bu ~36 cevap eder. Sınır, tek kişinin
# kotayı tüketmesini zorlaştırır.
RATE_LIMIT_PER_MINUTE = env_int("RATE_LIMIT_PER_MINUTE", 6)
RATE_LIMIT_PER_DAY = env_int("RATE_LIMIT_PER_DAY", 60)

# Arayüz aynı adresten sunulduğu için CORS gerekmez. Başka bir alan adından
# çağrılacaksa virgülle ayırarak yazılır: ALLOWED_ORIGINS=https://ime.ornek.edu.tr
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]

# Sitenin dışarıdan erişilen adresi (ör. https://ime.ornek.edu.tr): e-postalardaki
# panel ve şifre bağlantıları için. https:// ise uygulama yayında sayılır.
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
IS_PRODUCTION = PUBLIC_BASE_URL.startswith("https://")

# Yalnızca bu adreslerle gelen istekler kabul edilir. Aksi hâlde sahte bir Host
# başlığı, e-postayla giden şifre sıfırlama bağlantısını başka siteye çevirebilir.
# Ek adres gerekirse: ALLOWED_HOSTS=ime2.ornek.edu.tr
ALLOWED_HOSTS = ["localhost", "127.0.0.1"] + [
    h for h in [
        urlsplit(PUBLIC_BASE_URL).hostname or "",
        *(h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",")),
    ] if h
]

# /docs (Swagger): geliştirmede açık, yayında (https) ayrıca açılmadıkça kapalı
ENABLE_API_DOCS = env_flag("ENABLE_API_DOCS", default=not IS_PRODUCTION)

# Doğrulama uygulaması (2FA) kurmayan yönetici panelin geri kalanını kullanamaz
REQUIRE_ADMIN_2FA = env_flag("REQUIRE_ADMIN_2FA")

# Öğrenci kayıtları (sorular, geri bildirimler, kapanmış iletilen sorular) bu kadar gün
# sonra gece görevinde kalıcı olarak silinir (0 = silme). SSS başlıkları silinmez.
QUESTION_RETENTION_DAYS = env_int("QUESTION_RETENTION_DAYS", 365)
# Danışmana iletilen soruya bırakılan e-posta: cevap gönderilince silinir. Cevaplanmayan
# soruda ve gönderilemeyen cevapta bu kadar gün sonra silinir (0 = silme).
PENDING_EMAIL_RETENTION_DAYS = env_int("PENDING_EMAIL_RETENTION_DAYS", 90)
FAILED_EMAIL_RETENTION_DAYS = env_int("FAILED_EMAIL_RETENTION_DAYS", 30)
# Yönetici işlem kayıtlarının saklama süresi
AUDIT_RETENTION_DAYS = env_int("AUDIT_RETENTION_DAYS", 730)

# Saatle ilgili kararlar (danışman bildirim saatleri) bu saat diliminde verilir;
# sunucu UTC'de çalışsa da Türkiye saati esas alınır.
APP_TIMEZONE = os.getenv("APP_TIMEZONE", "Europe/Istanbul")

# Danışmana "yeni soru" e-postası yalnızca bu saatler arasında gönderilir
# (başlangıç dahil, bitiş hariç: 8-17 → 08:00-16:59). Dışında gelen sorular
# bekletilir ve saat başlayınca tek e-postada toplu bildirilir.
ADVISOR_NOTIFY_START_HOUR = env_int("ADVISOR_NOTIFY_START_HOUR", 8)
ADVISOR_NOTIFY_END_HOUR = env_int("ADVISOR_NOTIFY_END_HOUR", 17)


def production_warnings() -> list[str]:
    """Yayına uygun olmayan ayarlar; açılışta günlüğe yazılır."""
    if not IS_PRODUCTION:
        return []
    problems = []
    if POSTGRES_PASSWORD == "degistir_beni":
        problems.append("POSTGRES_PASSWORD örnek dosyadaki parola; değiştirin.")
    if not os.getenv("SECRET_KEY"):
        problems.append("SECRET_KEY tanımlı değil; uzun ve rastgele bir değer verin.")
    if ENABLE_API_DOCS:
        problems.append("ENABLE_API_DOCS açık; /docs herkese görünür.")
    if not REQUIRE_ADMIN_2FA:
        problems.append("REQUIRE_ADMIN_2FA kapalı; yöneticiler yalnızca şifreyle girebilir.")
    return problems
