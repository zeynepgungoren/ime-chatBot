"""Belge alımının ortak adımları: siteden indirme, PDF metni ve belgenin yeni
sürümünü (parçalar + vektörler) kaydetme. Yönerge, takvim ve duyuru bunları kullanır."""

from datetime import date

import httpx
import pymupdf
from sqlalchemy.orm import Session

from app.models.document import Document, DocumentChunk
from app.services.llm import get_embedding_model

IME_PAGE_URL = "https://ceng.balikesir.edu.tr/isletmede-mesleki-egitim"
# Mühendislik Fakültesi İME sayfası: buradan yalnızca İME başvuru formu alınır
MF_IME_PAGE_URL = "https://mf.balikesir.edu.tr/isletmede-mesleki-egitim"
HTTP_HEADERS = {"User-Agent": "BAUN-CENG-IME-Asistani/1.0"}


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
        for item, emb in zip(chunks, embeddings, strict=True)
    )
    return doc
