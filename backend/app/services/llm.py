"""Dış modeller: metin vektörleri (bge-m3, yerel) ve dil modeli (Groq).

Modeller ilk kullanımda bir kez yüklenir; API, gece görevi ve betikler aynı
nesneleri paylaşır.
"""

import os
import re
import time
from functools import lru_cache

from groq import Groq, RateLimitError
from sentence_transformers import SentenceTransformer

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"

# Dakikalık sınıra (TPM/RPM) takılınca Groq'un söylediği süre kadar beklenip yeniden
# denenir: gece görevi cevapları art arda ürettiği için küçük dakikalık kotalarda
# (ör. 8000 token/dakika) ikinci cevapta takılır. Günlük sınırda (RPD/TPD) ya da
# uzun beklemede hemen hata verilir; öğrenci dakikalarca beklememeli.
MAX_RATE_LIMIT_RETRIES = 3
MAX_RATE_LIMIT_WAIT_SECONDS = 65.0
_RETRY_AFTER_RE = re.compile(r"try again in (?:(\d+)m)?([\d.]+)s")


@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    return SentenceTransformer("BAAI/bge-m3")


def embed_query(query: str) -> list[float]:
    return get_embedding_model().encode(query, normalize_embeddings=True).tolist()


@lru_cache(maxsize=1)
def get_groq_client() -> Groq:
    # Tek istemci: bağlantı havuzu istekler arasında yeniden kullanılır
    return Groq(api_key=os.getenv("GROQ_API_KEY"))


def rate_limit_wait_seconds(error: RateLimitError) -> float | None:
    """Dakikalık sınırda beklenecek süre; günlük sınır veya uzun bekleme ise None."""
    message = str(error)
    if "per day" in message:
        return None
    match = _RETRY_AFTER_RE.search(message)
    if not match:
        return None
    seconds = int(match.group(1) or 0) * 60 + float(match.group(2))
    return seconds + 0.5 if seconds <= MAX_RATE_LIMIT_WAIT_SECONDS else None


def complete(system_prompt: str, user_content: str, temperature: float = 0) -> str:
    """Dil modelinden tek cevap alır (sistem talimatı + kullanıcı mesajı)."""
    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        try:
            return _complete_once(system_prompt, user_content, temperature)
        except RateLimitError as error:
            wait = rate_limit_wait_seconds(error)
            if wait is None or attempt == MAX_RATE_LIMIT_RETRIES:
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _complete_once(system_prompt: str, user_content: str, temperature: float) -> str:
    completion = get_groq_client().chat.completions.create(
        model=os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL),
        temperature=temperature,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    )
    return (completion.choices[0].message.content or "").strip()
