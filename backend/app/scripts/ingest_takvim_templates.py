import hashlib
import re
from urllib.parse import urljoin

import fitz  # PyMuPDF
import httpx
from app.core.database import SessionLocal
from app.models.document import Document, DocumentChunk, Template
from bs4 import BeautifulSoup
from sentence_transformers import SentenceTransformer
from sqlalchemy.orm import Session

IME_PAGE_URL = "https://ceng.balikesir.edu.tr/isletmede-mesleki-egitim"


def fetch_page_links() -> tuple[str | None, list[dict]]:
    """İME sayfasından Akademik Takvim PDF linkini ve şablon belgelerin linklerini bulur."""
    headers = {"User-Agent": "BAUN-CENG-IME-Asistani/1.0"}
    with httpx.Client(timeout=30.0, follow_redirects=True, headers=headers) as client:
        resp = client.get(IME_PAGE_URL)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

    takvim_url = None
    templates_found = []

    # Şablon belgeleri eşleştirmek için anahtar kelimeler
    template_rules = [
        (
            "işbirliği",
            "İME İşbirliği ve Başvuru Protokolü",
            "protokol, sözleşme, başvuru, işbirliği, imza",
        ),
        (
            "protokol",
            "İME İşbirliği ve Başvuru Protokolü",
            "protokol, sözleşme, başvuru, işbirliği, imza",
        ),
        (
            "rapor",
            "İME Final Raporu Şablonu",
            "rapor, final raporu, yazım, şablon, format",
        ),
        ("poster", "İME Final Posteri Şablonu", "poster, sunum, jüri, görsel, şablon"),
        ("sunum", "İME Bilgilendirme Sunumu", "sunum, bilgilendirme, tanıtım, slayt"),
    ]

    for link in soup.find_all("a", href=True):
        text = link.get_text(strip=True)
        text_lower = text.lower()
        href = str(link.get("href") or "")
        full_url = urljoin(IME_PAGE_URL, href)

        # 1. Akademik Takvim PDF bağlantısı
        if "takvim" in text_lower and href.lower().endswith(".pdf"):
            takvim_url = full_url
            continue

        # 2. Şablon / Form / Sunum bağlantıları
        for key, title, keywords in template_rules:
            if key in text_lower and "yönerge" not in text_lower:
                ext = "LINK"
                for fmt in (".docx", ".doc", ".pdf", ".pptx", ".ppt"):
                    if href.lower().endswith(fmt):
                        ext = fmt.lstrip(".").upper()
                        break

                templates_found.append(
                    {
                        "name": text if len(text) > 5 else title,
                        "file_path": full_url,
                        "file_format": ext,
                        "keywords": keywords,
                    }
                )
                break

    return takvim_url, templates_found


def parse_takvim_chunks(pdf_bytes: bytes) -> list[dict]:
    """Akademik takvim PDF'ini satır/madde bazlı anlamlı parçalara böler."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    full_text = "\n".join(str(page.get_text("text")) for page in doc)
    full_text = re.sub(r"\n{2,}", "\n", full_text).strip()

    lines = [line.strip() for line in full_text.split("\n") if line.strip()]
    chunks = []

    # Takvimdeki tarih ve süreç satırlarını bağlam koruyarak grupla
    buffer = []
    for line in lines:
        buffer.append(line)
        if len(" ".join(buffer)) >= 350:
            block = " ".join(buffer)
            chunks.append(
                {
                    "article_no": "İME Akademik Takvimi",
                    "content": f"İME Akademik Takvimi (2025-2026 Dönemi):\n{block}",
                }
            )
            buffer = []

    if buffer:
        chunks.append(
            {
                "article_no": "İME Akademik Takvimi",
                "content": f"İME Akademik Takvimi (2025-2026 Dönemi):\n{' '.join(buffer)}",
            }
        )

    return chunks


def ingest_all():
    print("1. İME web sayfası taranıyor...")
    takvim_url, templates_found = fetch_page_links()

    db: Session = SessionLocal()
    try:
        # --- A. AKADEMİK TAKVİM AKTARIMI ---
        if takvim_url:
            print(f"2. Akademik Takvim bulundu: {takvim_url}")
            headers = {"User-Agent": "BAUN-CENG-IME-Asistani/1.0"}
            with httpx.Client(
                timeout=30.0, follow_redirects=True, headers=headers
            ) as client:
                pdf_bytes = client.get(takvim_url).content

            file_hash = hashlib.sha256(pdf_bytes).hexdigest()
            existing = (
                db.query(Document)
                .filter(
                    Document.doc_type == "takvim",
                    Document.file_hash == file_hash,
                    Document.is_active.is_(True),
                )
                .first()
            )

            if existing:
                print("   -> Akademik Takvim zaten güncel, atlandı.")
            else:
                chunks_data = parse_takvim_chunks(pdf_bytes)
                print(
                    f"   -> Takvim {len(chunks_data)} parçaya ayrıldı, vektörleştiriliyor..."
                )
                model = SentenceTransformer("BAAI/bge-m3")
                embeddings = model.encode(
                    [c["content"] for c in chunks_data], normalize_embeddings=True
                )

                db.query(Document).filter(
                    Document.doc_type == "takvim", Document.is_active.is_(True)
                ).update({"is_active": False})

                new_doc = Document(
                    doc_type="takvim",
                    title="İME Akademik Takvimi",
                    source_url=takvim_url,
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
                print("   -> Akademik Takvim veritabanına kaydedildi.")
        else:
            print("UYARI: Sayfada Akademik Takvim PDF bağlantısı bulunamadı.")

        # --- B. ŞABLON BELGELERİN AKTARIMI ---
        print(f"3. Şablon belgeler işleniyor ({len(templates_found)} adet bulundu)...")
        db.query(Template).delete()  # Güncel listeyi temiz yazmak için

        for tpl in templates_found:
            db.add(
                Template(
                    name=tpl["name"],
                    file_path=tpl["file_path"],
                    file_format=tpl["file_format"],
                    keywords=tpl["keywords"],
                )
            )

        db.commit()
        print("4. Tüm işlemler başarıyla tamamlandı.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    ingest_all()
