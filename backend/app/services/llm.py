"""Dış modeller: metin vektörleri (bge-m3, yerel) ve dil modeli (Groq).

Modeller ilk kullanımda bir kez yüklenir; API, gece görevi ve betikler aynı
nesneleri paylaşır.
"""

import os
from functools import lru_cache

from groq import Groq
from sentence_transformers import SentenceTransformer

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"


@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    return SentenceTransformer("BAAI/bge-m3")


def embed_query(query: str) -> list[float]:
    return get_embedding_model().encode(query, normalize_embeddings=True).tolist()


@lru_cache(maxsize=1)
def get_groq_client() -> Groq:
    # Tek istemci: bağlantı havuzu istekler arasında yeniden kullanılır
    return Groq(api_key=os.getenv("GROQ_API_KEY"))


def complete(system_prompt: str, user_content: str, temperature: float = 0) -> str:
    """Dil modelinden tek cevap alır (sistem talimatı + kullanıcı mesajı)."""
    completion = get_groq_client().chat.completions.create(
        model=os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL),
        temperature=temperature,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    )
    return (completion.choices[0].message.content or "").strip()
