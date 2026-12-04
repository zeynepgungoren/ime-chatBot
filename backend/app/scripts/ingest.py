import hashlib
import re
import sys
from datetime import date
from urllib.parse import urljoin

import httpx
import pymupdf
from app.core.database import SessionLocal
from app.models.document import Document, DocumentChunk
from app.services.rag_service import get_embedding_model, tr_lower
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

IME_PAGE_URL = "https://ceng.balikesir.edu.tr/isletmede-mesleki-egitim"
HTTP_HEADERS = {"User-Agent": "BAUN-CENG-IME-Asistani/1.0"}
# Mevcut yönergeden 35 parça çıkıyor; bunun çok altı ayrıştırmanın bozulduğunu gösterir
MIN_YONERGE_CHUNKS = 10


def http_client() -> httpx.Client:
    return httpx.Client(timeout=30.0, follow_redirects=True, headers=HTTP_HEADERS)


def download_pdf(client: httpx.Client, url: str) -> bytes:
    resp = client.get(url)
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF"):
        raise ValueError(f"İndirilen dosya PDF değil: {url}")
    return resp.content


def pdf_text(pdf_bytes: bytes) -> str:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        return "\n".join(str(page.get_text("text")) for page in doc)


def find_active_document(db: Session, doc_type: str, file_hash: str) -> Document | None:
    """Aynı içerikli (hash) aktif belge varsa onu döndürür (değişmemiş demektir)."""
    return (
        db.query(Document)
        .filter(
            Document.doc_type == doc_type,
            Document.file_hash == file_hash,
            Document.is_active.is_(True),
        )
        .first()
    )


def save_document_version(
    db: Session,
    *,
    doc_type: str,
    title: str,
    source_url: str,
    pdf_bytes: bytes,
    file_hash: str,
    academic_year: str,
    chunks: list[dict],
    published_at: date | None = None,
    replace_same_title_only: bool = False,
) -> Document:
    """Belgenin yeni sürümünü parçaları ve vektörleriyle ekler, eski sürümü pasife çeker.
    Commit çağırana bırakılır (hata olursa hiçbir şey değişmesin diye).

    Yönerge ve takvimden aynı anda tek bir aktif sürüm olur. Duyurular ise bir arada
    durur (replace_same_title_only): yalnızca aynı başlıklı duyurunun eski sürümü kapanır."""
    # API içinde zaten yüklüyse aynı model kullanılır
    embeddings = get_embedding_model().encode(
        [c["content"] for c in chunks], normalize_embeddings=True
    )
    old_versions = db.query(Document).filter(
        Document.doc_type == doc_type, Document.is_active.is_(True)
    )
    if replace_same_title_only:
        old_versions = old_versions.filter(Document.title == title)
    old_versions.update({"is_active": False})

    doc = Document(
        doc_type=doc_type,
        title=title,
        source_url=source_url,
        file_hash=file_hash,
        academic_year=academic_year,
        published_at=published_at,
        raw_pdf=pdf_bytes,
        is_active=True,
    )
    db.add(doc)
    db.flush()
    db.add_all(
        DocumentChunk(
            document_id=doc.id,
            article_no=item["article_no"],
            content=item["content"],
            embedding=emb.tolist(),
        )
        for item, emb in zip(chunks, embeddings)
    )
    return doc


def fetch_yonerge_pdf_bytes() -> tuple[bytes, str]:
    """İME web sayfasından güncel yönerge PDF bağlantısını bulur ve belleğe indirir."""
    with http_client() as client:
        page_resp = client.get(IME_PAGE_URL)
        page_resp.raise_for_status()

        soup = BeautifulSoup(page_resp.text, "html.parser")
        pdf_url = None
        for link in soup.find_all("a", href=True):
            text = tr_lower(link.get_text(strip=True))
            href = str(link.get("href") or "")
            if ("yönerge" in text or "yonerge" in text) and href.lower().endswith(".pdf"):
                pdf_url = urljoin(IME_PAGE_URL, href)
                break

        if not pdf_url:
            raise ValueError("İME sayfasında yönerge PDF bağlantısı bulunamadı.")
        return download_pdf(client, pdf_url), pdf_url


def parse_pdf_to_chunks(pdf_bytes: bytes) -> list[dict]:
    """Bellekteki PDF baytlarını madde/bent sınırlarına göre parçalar."""
    return chunk_yonerge_text(pdf_text(pdf_bytes))


def chunk_yonerge_text(full_text: str) -> list[dict]:
    """parse_pdf_to_chunks'ın metin kısmı (PDF'siz test edilebilsin diye ayrı)."""
    # Satır sonu tirelerini ve fazla boşlukları temizle
    full_text = re.sub(r"-\n", "", full_text)
    full_text = re.sub(r"\n{2,}", "\n", full_text)

    # MADDE başlıklarına göre böl (MADDE 1-, Madde 10-, Madde 11 – vb.)
    pattern = re.compile(r"(?=(?:MADDE|Madde)\s+\d+\s*[-–])")
    raw_sections = [s.strip() for s in pattern.split(full_text) if s.strip()]
    raw_sections = _move_titles_to_next_section(raw_sections)

    chunks = []
    for section in raw_sections:
        header_match = re.search(r"(?:MADDE|Madde)\s+(\d+)", section)
        article_no = f"Madde {header_match.group(1)}" if header_match else "Genel"

        # Uzun maddeleri (Madde 11) fıkra ve bentlere böl
        if header_match and len(section) > LONG_ARTICLE_CHARS:
            chunks.extend(_split_long_article(article_no, section))
        else:
            chunks.append(_yonerge_chunk(article_no, section))

    return chunks


LONG_ARTICLE_CHARS = 1200
_BENT_SPLIT_RE = re.compile(r"(?=\n[a-zçğıöşü]\)\s)")
_FIKRA_SPLIT_RE = re.compile(r"(?=\n\(\d+\)\s)")
_SECTION_TITLE_RE = re.compile(r"^[^.;:]{2,60}:?$")  # "Kapsam", "Dekanın Görev ve Yetkileri:"


def _yonerge_chunk(label: str, text: str, context: str = "") -> dict:
    heading = f"İME Uygulama Yönergesi - {label}"
    if context:
        heading += f" ({context})"
    return {"article_no": label, "content": f"{heading}:\n{text}"}


def _move_titles_to_next_section(sections: list[str]) -> list[str]:
    """PDF'te madde başlığı ("Kapsam", "Tanımlar") 'MADDE n' satırından önce
    gelir ve bölme sonrası bir önceki maddenin sonunda kalır. Başlığı (ve varsa
    "İKİNCİ BÖLÜM ..." satırlarını) ait olduğu maddeye taşır."""
    result = list(sections)
    for i in range(len(result) - 1):
        lines = result[i].split("\n")
        moved: list[str] = []
        # Sondaki kısa başlık satırlarını topla (en fazla 4: bölüm adı + başlık);
        # aradaki boş satırları atla
        while len(lines) > 1 and len(moved) < 4:
            last = lines[-1].strip()
            if not last:
                lines.pop()
            elif _SECTION_TITLE_RE.match(last):
                moved.insert(0, lines.pop().strip())
            else:
                break
        if moved and re.search(r"(?:MADDE|Madde)\s+\d+", result[i + 1]):
            result[i] = "\n".join(lines).strip()
            result[i + 1] = "\n".join(moved) + "\n" + result[i + 1]
    return result


def _split_long_article(article_no: str, section: str) -> list[dict]:
    """Maddeyi fıkra (1), (2)... ve bent a), b)... olarak böler.

    Etiket fıkrayı da içerir ("Madde 11(2)-c"); farklı fıkralardaki aynı harfli
    bentler (11(1)-c ve 11(2)-c) böylece karışmaz. Fıkranın giriş cümlesi
    ("İME uygulamasına başvuracak öğrenciler için aranan şartlar şunlardır")
    her bendin başlığına bağlam olarak eklenir.
    """
    chunks = []
    fikralar = [f.strip() for f in _FIKRA_SPLIT_RE.split("\n" + section) if f.strip()]
    for fikra in fikralar:
        parts = [p.strip() for p in _BENT_SPLIT_RE.split(fikra) if p.strip()]
        intro = parts[0] if parts and not re.match(r"^[a-zçğıöşü]\)", parts[0]) else ""
        # "(1)" satır başında ("(2) İME ...") veya madde başlığının ardında
        # ("Madde 11- (1) İME ...") olabilir; yalnızca giriş kısmında ara
        fikra_match = re.search(r"\((\d+)\)\s", intro)
        fikra_no = fikra_match.group(1) if fikra_match else None
        # Bağlam olarak fıkranın giriş cümlesi: "(2) " ve "Madde 11- (1)" önekleri olmadan
        context = re.sub(r"^.*?\(\d+\)\s*", "", intro.replace("\n", " "), count=1)
        context = re.sub(r"(?:MADDE|Madde)\s+\d+\s*[-–]\s*", "", context).strip(" :;")

        if intro:
            label = f"{article_no}({fikra_no})" if fikra_no else article_no
            chunks.append(_yonerge_chunk(label, intro))
        for part in parts[1:] if intro else parts:
            bent = re.match(r"^([a-zçğıöşü])\)", part)
            label = article_no
            if fikra_no:
                label += f"({fikra_no})"
            if bent:
                label += f"-{bent.group(1)}"
            chunks.append(_yonerge_chunk(label, part, context))
    return chunks


def ingest_yonerge(force: bool = False) -> str:
    """Yönergeyi siteden çeker; değiştiyse yeni sürümü kaydeder.

    force=True: PDF değişmemiş olsa da yeniden parçalayıp kaydeder
    (ayrıştırma kodu değiştiğinde gerekir).

    Dönüş: "güncellendi" veya "değişmedi". Hata olursa (site erişilemez, PDF
    bozuk, madde bulunamadı) istisna fırlatır ve veritabanındaki yönergeye dokunmaz.
    """
    print("1. İME web sayfasından yönerge PDF'i çekiliyor...")
    pdf_bytes, pdf_url = fetch_yonerge_pdf_bytes()
    file_hash = hashlib.sha256(pdf_bytes).hexdigest()

    db: Session = SessionLocal()
    try:
        if find_active_document(db, "yonerge", file_hash) and not force:
            print("Yönerge zaten güncel (hash eşleşti), işlem yapılmadı (yeniden işlemek için --force).")
            return "değişmedi"

        print("2. PDF metni maddelere ayrıştırılıyor...")
        chunks_data = parse_pdf_to_chunks(pdf_bytes)
        print(f"Toplam {len(chunks_data)} madde/bent parçası çıkarıldı.")
        # Sayfa veya PDF biçimi değiştiyse elimizdeki çalışan yönergeyi bozma
        if len(chunks_data) < MIN_YONERGE_CHUNKS:
            raise ValueError(
                f"Yönergeden yalnızca {len(chunks_data)} parça çıktı; PDF biçimi "
                "değişmiş olabilir. Mevcut yönerge korunuyor."
            )

        print("3. Embedding modeli (BAAI/bge-m3) ile vektörler üretiliyor...")
        save_document_version(
            db,
            doc_type="yonerge",
            title="İME Uygulama Yönergesi",
            source_url=pdf_url,
            pdf_bytes=pdf_bytes,
            file_hash=file_hash,
            academic_year="2025-2026",
            chunks=chunks_data,
        )
        db.commit()
        print("4. Yönerge PDF'i ve vektör parçaları veritabanına başarıyla kaydedildi.")
        return "güncellendi"
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    ingest_yonerge(force="--force" in sys.argv)
