"""Soru-cevap biçimindeki bir bölüm duyurusunu (PDF) bilgi tabanına ekler.

Örnek: "Bitirme Projesi ve İME Projesi Poster Sunumu / Final Dosyası Hakkında Sık
Sorulan Sorular" (13.06.2026). Her numaralı soru, cevabıyla birlikte ayrı bir parça
olur. Cevaplarda kaynak "13.06.2026 tarihli bölüm duyurusu" olarak gösterilir;
duyuru eskiyse cevabın sonuna güncellik notu eklenir (rag_service).

Kullanım (backend klasöründen):
    python -m app.scripts.ingest_duyuru <pdf yolu> --tarih 2026-06-13 [--url <duyuru adresi>] [--force]

Aynı başlıklı duyurunun yeni bir PDF'i eklenirse eskisi pasife çekilir; farklı
başlıklı duyurular bir arada durur. Gece görevi duyurulara dokunmaz.
"""

import argparse
import hashlib
import re
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from app.core.database import SessionLocal  # noqa: E402
from app.scripts.ingest import find_active_document, pdf_text, save_document_version  # noqa: E402

# Bundan az soru çıkarsa ayrıştırma bozulmuş demektir (mevcut duyuruda 23 soru var)
MIN_DUYURU_QUESTIONS = 3

_SECTION_RE = re.compile(r"^([A-ZÇĞİÖŞÜ])\.\s+(\S.*)$")  # "B. İME Projesine Özel Sorular"
_QUESTION_RE = re.compile(r"^(\d{1,2})\.\s*(.*)$")  # "15. İME final raporunda ...?" veya "11."


def academic_year_of(day: date) -> str:
    """Eylül ve sonrası yeni akademik yılın başıdır: 13.06.2026 -> '2025-2026'."""
    start = day.year if day.month >= 9 else day.year - 1
    return f"{start}-{start + 1}"


_LIST_ITEM_RE = re.compile(r"^(?:[●•▪-]\s*|\d{1,2}\.\s+)")


def _join_answer(lines: list[str]) -> str:
    """PDF satır kaymalarını birleştirir; madde ("● ...", "1. ...") satırlarını ayrı tutar."""
    out: list[str] = []
    for line in lines:
        if not out or _LIST_ITEM_RE.match(line):
            out.append(line)
        else:
            out[-1] += " " + line
    return "\n".join(out)


def chunk_duyuru_text(full_text: str, published_at: date) -> tuple[str, list[dict]]:
    """Duyuru metnini (başlık, parçalar) olarak döndürür.

    Soru başlangıcı, sıradaki numarayla başlayan satırdır ("1.", "2.", ...). Sıra
    takip edildiği için cevapların içindeki numaralı listeler ("1. Özgünlük") soru
    sanılmaz. Numara tek başına bir satırdaysa ("11.") soru bir sonraki satırdadır.
    """
    lines = [line.strip() for line in full_text.split("\n")]
    lines = [line for line in lines if line]

    # Başlık: "Değerli öğrencilerimiz" ya da ilk bölüm başlığına kadar olan satırlar
    title_lines: list[str] = []
    for line in lines:
        if line.lower().startswith("değerli") or _SECTION_RE.match(line) or _QUESTION_RE.match(line):
            break
        title_lines.append(line)
    title = " ".join(title_lines) or "Bölüm Duyurusu"

    questions: list[dict] = []
    section = ""
    expected = 1
    i = 0
    while i < len(lines):
        line = lines[i]
        q_match = _QUESTION_RE.match(line)
        s_match = _SECTION_RE.match(line)
        if q_match and int(q_match.group(1)) == expected:
            text = q_match.group(2).strip()
            if not text and i + 1 < len(lines):
                i += 1
                text = lines[i]
            questions.append({"no": expected, "section": section, "question": text, "answer": []})
            expected += 1
        elif s_match and not q_match:
            section = s_match.group(2).strip()
        elif questions:
            questions[-1]["answer"].append(line)
        i += 1

    date_text = published_at.strftime("%d.%m.%Y")
    chunks = []
    for q in questions:
        heading = f"{date_text} tarihli bölüm duyurusu - {title}"
        if q["section"]:
            heading += f" ({q['section']})"
        chunks.append({
            "article_no": f"Soru {q['no']}",
            "content": f"{heading}:\nSoru: {q['question']}\nCevap: {_join_answer(q['answer'])}",
        })
    return title, chunks


def ingest_duyuru(pdf_path: Path, published_at: date, url: str | None, force: bool = False) -> str:
    pdf_bytes = pdf_path.read_bytes()
    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError(f"Dosya PDF değil: {pdf_path}")
    file_hash = hashlib.sha256(pdf_bytes).hexdigest()

    title, chunks = chunk_duyuru_text(pdf_text(pdf_bytes), published_at)
    print(f"Duyuru: {title} ({published_at:%d.%m.%Y}), {len(chunks)} soru bulundu.")
    if len(chunks) < MIN_DUYURU_QUESTIONS:
        raise ValueError(f"Duyurudan yalnızca {len(chunks)} soru çıktı; PDF biçimi beklenenden farklı.")

    db = SessionLocal()
    try:
        if find_active_document(db, "duyuru", file_hash) and not force:
            print("Bu duyuru zaten kayıtlı (hash eşleşti); yeniden işlemek için --force.")
            return "değişmedi"
        print("Vektörler üretiliyor...")
        save_document_version(
            db,
            doc_type="duyuru",
            title=title,
            source_url=url,
            pdf_bytes=pdf_bytes,
            file_hash=file_hash,
            academic_year=academic_year_of(published_at),
            chunks=chunks,
            published_at=published_at,
            replace_same_title_only=True,
        )
        db.commit()
        print("Duyuru bilgi tabanına eklendi.")
        return "güncellendi"
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Soru-cevap biçimindeki bölüm duyurusunu ekler.")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--tarih", required=True, type=date.fromisoformat, help="Yayın tarihi (YYYY-AA-GG)")
    parser.add_argument("--url", default=None, help="Duyurunun web adresi (isteğe bağlı)")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    ingest_duyuru(args.pdf, args.tarih, args.url, args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
