"""Bölümün İME sayfasında yayımlanan "Sıkça Sorulan Sorular (SSS)" belgesi (PDF).

Belge siteden çekilir; her numaralı soru cevabıyla birlikte ayrı bir parça olur.
Cevaplarda kaynak "İME Sıkça Sorulan Sorular" olarak gösterilir (rag_service).
Gece görevi her gece sayfaya bakar; PDF değişmediyse (hash aynı) veritabanına
dokunmaz, değiştiyse yeni sürümü kaydedip eskisini pasife çeker.

Bu belge, bölümün kendi yayımladığı soru-cevaplardır. Arayüzdeki SSS paneli
(öğrenci sorularından derlenen faq_items) bundan ayrıdır.

Komut satırı (backend klasöründen):  python -m app.scripts.ingest_sss [--force]
"""

import hashlib
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.text import tr_lower
from app.services.ingest.common import (
    IME_PAGE_URL,
    download_pdf,
    find_active_document,
    http_client,
    pdf_text,
    save_document_version,
)

SSS_DOC_TYPE = "sss"
SSS_TITLE = "İME Sıkça Sorulan Sorular"
# Mevcut belgede 16 soru var; bunun çok altı ayrıştırmanın bozulduğunu gösterir
MIN_SSS_QUESTIONS = 5

# "5. İşveren öğrenciye maaş ödemek zorunda mı?" Soru satırı "?" ile biter.
_QUESTION_RE = re.compile(r"^(\d{1,2})\.\s*(\S.*\?)\s*$")
_INVISIBLE = str.maketrans({"​": "", " ": " "})
_BULLET_RE = re.compile(r"^[●•▪○◦]\s*")
_NUMBERED_RE = re.compile(r"^\d{1,2}\.\s+")


def find_sss_pdf_url(soup: BeautifulSoup) -> str | None:
    """İME sayfasında bağlantı metni "Sıkça Sorulan Sorular" olan PDF'in adresi."""
    for link in soup.find_all("a", href=True):
        text = tr_lower(link.get_text(" ", strip=True))
        href = str(link.get("href") or "")
        if ("sıkça sorulan" in text or "sık sorulan" in text or "(sss)" in text) and (
            href.lower().split("?")[0].endswith(".pdf")
        ):
            return urljoin(IME_PAGE_URL, href)
    return None


def _join_answer(lines: list[str]) -> str:
    """Cevap satırlarını birleştirir: madde işaretli ve numaralı satırlar yeni satırda
    "- " / "1. " ile başlar, PDF'in kırdığı satırlar önceki satıra eklenir."""
    out: list[str] = []
    for line in lines:
        if _BULLET_RE.match(line):
            out.append("- " + _BULLET_RE.sub("", line))
        elif _NUMBERED_RE.match(line) or not out:
            out.append(line)
        else:
            out[-1] += " " + line
    return "\n".join(out)


def chunk_sss_text(full_text: str) -> list[dict]:
    """Metni soru-cevap parçalarına böler.

    Sorular 1, 2, 3... diye sırayla numaralıdır; cevabın içindeki numaralı liste
    ("1. Önce kendi bulduğu işletmelerle...") sıradaki soru numarasını taşımadığı
    veya "?" ile bitmediği için soru sayılmaz."""
    lines = [
        re.sub(r"\s+", " ", line.translate(_INVISIBLE)).strip()
        for line in full_text.splitlines()
    ]
    questions: list[dict] = []
    for line in lines:
        if not line:
            continue
        match = _QUESTION_RE.match(line)
        if match and int(match.group(1)) == len(questions) + 1:
            questions.append({"no": int(match.group(1)), "question": match.group(2), "answer": []})
        elif questions:
            questions[-1]["answer"].append(line)
    return [
        {
            "article_no": f"Soru {q['no']}",
            "content": (
                f"{SSS_TITLE} (bölüm web sayfası) - Soru {q['no']}:\n"
                f"Soru: {q['question']}\nCevap: {_join_answer(q['answer'])}"
            ),
        }
        for q in questions
        if q["answer"]
    ]


def ingest_sss(force: bool = False) -> str:
    """SSS belgesini siteden çeker; değiştiyse yeni sürümü kaydeder.

    Dönüş: "güncellendi", "değişmedi" veya sayfada bulunamazsa "hata: bulunamadı"
    (kayıtlı belge korunur). Site erişilemezse veya PDF bozuksa istisna fırlatır ve
    veritabanına dokunmaz.
    """
    with http_client() as client:
        page = client.get(IME_PAGE_URL)
        page.raise_for_status()
        pdf_url = find_sss_pdf_url(BeautifulSoup(page.text, "html.parser"))
        if not pdf_url:
            print("UYARI: İME sayfasında SSS bağlantısı bulunamadı; kayıtlı SSS korunuyor.")
            return "hata: bulunamadı"
        pdf_bytes = download_pdf(client, pdf_url)
    file_hash = hashlib.sha256(pdf_bytes).hexdigest()

    db: Session = SessionLocal()
    try:
        if find_active_document(db, SSS_DOC_TYPE, file_hash) and not force:
            print("SSS zaten güncel (hash eşleşti), işlem yapılmadı (yeniden işlemek için --force).")
            return "değişmedi"

        chunks = chunk_sss_text(pdf_text(pdf_bytes))
        print(f"SSS: {len(chunks)} soru bulundu ({pdf_url}).")
        if len(chunks) < MIN_SSS_QUESTIONS:
            raise ValueError(
                f"SSS belgesinden yalnızca {len(chunks)} soru çıktı; PDF biçimi değişmiş "
                "olabilir. Kayıtlı SSS korunuyor."
            )
        save_document_version(
            db,
            doc_type=SSS_DOC_TYPE,
            title=SSS_TITLE,
            source_url=pdf_url,
            pdf_bytes=pdf_bytes,
            file_hash=file_hash,
            academic_year="",
            chunks=chunks,
        )
        db.commit()
        print("SSS belgesi bilgi tabanına kaydedildi.")
        return "güncellendi"
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
