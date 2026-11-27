import hashlib
import re
from urllib.parse import urljoin

import fitz  # PyMuPDF
import httpx
from app.core.database import SessionLocal
from app.models.document import Document, DocumentChunk
from app.services.rag_service import get_embedding_model
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

IME_PAGE_URL = "https://ceng.balikesir.edu.tr/isletmede-mesleki-egitim"
# Mevcut yönergeden 35 parça çıkıyor; bunun çok altı ayrıştırmanın bozulduğunu gösterir
MIN_YONERGE_CHUNKS = 10


def fetch_yonerge_pdf_bytes() -> tuple[bytes, str]:
    """İME web sayfasından güncel yönerge PDF bağlantısını bulur ve belleğe indirir."""
    headers = {"User-Agent": "BAUN-CENG-IME-Asistani/1.0"}
    with httpx.Client(timeout=30.0, follow_redirects=True, headers=headers) as client:
        page_resp = client.get(IME_PAGE_URL)
        page_resp.raise_for_status()

        soup = BeautifulSoup(page_resp.text, "html.parser")
        pdf_url = None

        for link in soup.find_all("a", href=True):
            text = link.get_text(strip=True).lower()
            href = str(link.get("href") or "")
            if ("yönerge" in text or "yonerge" in text) and href.lower().endswith(
                ".pdf"
            ):
                pdf_url = urljoin(IME_PAGE_URL, href)
                break

        if not pdf_url:
            raise ValueError("İME sayfasında yönerge PDF bağlantısı bulunamadı.")

        pdf_resp = client.get(pdf_url)
        pdf_resp.raise_for_status()
        if not pdf_resp.content.startswith(b"%PDF"):
            raise ValueError(f"İndirilen yönerge dosyası PDF değil: {pdf_url}")
        return pdf_resp.content, pdf_url


def parse_pdf_to_chunks(pdf_bytes: bytes) -> list[dict]:
    """Bellekteki PDF baytlarını madde/bent sınırlarına göre parçalar."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    full_text = "\n".join(str(page.get_text("text")) for page in doc)

    # Satır sonu tirelerini ve fazla boşlukları temizle
    full_text = re.sub(r"-\n", "", full_text)
    full_text = re.sub(r"\n{2,}", "\n", full_text)

    # MADDE başlıklarına göre böl (MADDE 1-, Madde 10-, Madde 11 – vb.)
    pattern = re.compile(r"(?=(?:MADDE|Madde)\s+\d+\s*[-–])")
    raw_sections = [s.strip() for s in pattern.split(full_text) if s.strip()]

    chunks = []
    for section in raw_sections:
        header_match = re.match(r"((?:MADDE|Madde)\s+\d+)", section)
        article_no = header_match.group(1) if header_match else "Genel"

        # Madde 11 çok uzun olduğu için bentlere (a), b), ç)...) böl
        if "11" in article_no and len(section) > 1200:
            sub_pattern = re.compile(r"(?=\n[a-zçğıöşü]\)\s)")
            sub_parts = [p.strip() for p in sub_pattern.split(section) if p.strip()]
            for part in sub_parts:
                bent_match = re.match(r"^([a-zçğıöşü])\)", part)
                bent_label = (
                    f"{article_no}({bent_match.group(1)})" if bent_match else article_no
                )
                chunks.append(
                    {
                        "article_no": bent_label,
                        "content": f"İME Uygulama Yönergesi - {bent_label}:\n{part}",
                    }
                )
        else:
            chunks.append(
                {
                    "article_no": article_no,
                    "content": f"İME Uygulama Yönergesi - {article_no}:\n{section}",
                }
            )

    return chunks


def ingest_yonerge() -> str:
    """Yönergeyi siteden çeker; değiştiyse yeni sürümü kaydeder.

    Dönüş: "güncellendi" veya "değişmedi". Hata olursa (site erişilemez, PDF
    bozuk, madde bulunamadı) istisna fırlatır ve veritabanındaki yönergeye dokunmaz.
    """
    print("1. İME web sayfasından yönerge PDF'i çekiliyor...")
    pdf_bytes, pdf_url = fetch_yonerge_pdf_bytes()
    file_hash = hashlib.sha256(pdf_bytes).hexdigest()

    db: Session = SessionLocal()
    try:
        existing = (
            db.query(Document)
            .filter(
                Document.doc_type == "yonerge",
                Document.file_hash == file_hash,
                Document.is_active == True,
            )
            .first()
        )

        if existing:
            print("Yönerge zaten güncel (hash eşleşti), işlem yapılmadı.")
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

        print("3. Embedding modeli (BAAI/bge-m3) yükleniyor ve vektörler üretiliyor...")
        model = get_embedding_model()  # API içinde zaten yüklüyse aynı model kullanılır
        texts = [c["content"] for c in chunks_data]
        embeddings = model.encode(texts, normalize_embeddings=True)

        # Varsa eski aktif sürümü pasife çek
        db.query(Document).filter(
            Document.doc_type == "yonerge", Document.is_active == True
        ).update({"is_active": False})

        new_doc = Document(
            doc_type="yonerge",
            title="İME Uygulama Yönergesi",
            source_url=pdf_url,
            file_hash=file_hash,
            academic_year="2025-2026",
            raw_pdf=pdf_bytes,
            is_active=True,
        )
        db.add(new_doc)
        db.flush()

        for item, emb in zip(chunks_data, embeddings):
            db.add(
                DocumentChunk(
                    document_id=new_doc.id,
                    article_no=item["article_no"],
                    content=item["content"],
                    embedding=emb.tolist(),
                )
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
    ingest_yonerge()
