import hashlib
import re
import sys
from urllib.parse import urljoin, urlparse

import httpx
from app.core.database import SessionLocal
from app.models.document import Template
from app.scripts.ingest import (
    IME_PAGE_URL,
    download_pdf,
    find_active_document,
    http_client,
    pdf_text,
    save_document_version,
)
from app.services.rag_service import tr_lower
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

DUYURULAR_URL = "https://ceng.balikesir.edu.tr/duyurular"

DUYURU_MAX_PAGES = 3  # Takvim duyurusu için taranacak duyuru listesi sayfası
DUYURU_MAX_DEPTH = 2  # Duyurudan PDF'e kadar izlenecek en fazla ara sayfa
# Mevcut takvimden 9 parça çıkıyor; bunun altı ayrıştırmanın bozulduğunu gösterir
MIN_TAKVIM_CHUNKS = 3
# Duyuru detay sayfalarında asıl içeriği taşıyan blok (menü/kenar çubuğu hariç)
ARTICLE_CONTENT_SELECTOR = ".wp-block-baun-blocks-baun-news-article-content"

_TR_ASCII = str.maketrans("çğıöşü", "cgiosu")


def normalize_tr(text: str) -> str:
    """Türkçe metni karşılaştırma için küçük harfe ve ASCII'ye indirger."""
    return tr_lower(text).translate(_TR_ASCII)


def is_pdf_href(href: str) -> bool:
    return urlparse(href).path.lower().endswith(".pdf")


def is_ime_takvim_title(text: str) -> bool:
    """Başlık İME'ye ait bir takvim duyurusu mu?"""
    norm = normalize_tr(text)
    is_ime = re.search(r"\bime\b", norm) is not None or "mesleki egitim" in norm
    return is_ime and "takvim" in norm


def fetch_html(client: httpx.Client, url: str) -> BeautifulSoup:
    resp = client.get(url)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")


def find_takvim_announcement_url(client: httpx.Client) -> str | None:
    """Bölüm duyurularında en güncel İME takvim duyurusunun adresini bulur.

    Duyurular yeniden eskiye sıralı olduğu için ilk eşleşme en günceldir.
    """
    for page in range(1, DUYURU_MAX_PAGES + 1):
        page_url = DUYURULAR_URL if page == 1 else f"{DUYURULAR_URL}?page={page}"
        soup = fetch_html(client, page_url)
        for link in soup.find_all("a", href=True):
            href = urljoin(page_url, str(link["href"]))
            if "/duyurular/" not in urlparse(href).path:
                continue
            if is_ime_takvim_title(link.get_text(" ", strip=True)):
                return href
    return None


def find_takvim_pdf_url(client: httpx.Client, page_url: str, depth: int = 0) -> str | None:
    """Duyuru sayfasının içeriğinden yalnızca takvim PDF'ini bulur.

    Duyuru PDF'i doğrudan vermeyip başka bir duyuruya (örn. Dekanlık duyurusu)
    yönlendiriyorsa o sayfa da DUYURU_MAX_DEPTH'e kadar izlenir. Aynı sayfadaki
    başvuru formu, yönerge vb. bağlantılar 'takvim' içermedikleri için alınmaz.
    """
    soup = fetch_html(client, page_url)
    content = soup.select_one(ARTICLE_CONTENT_SELECTOR) or soup
    links = [
        (urljoin(page_url, str(a["href"])), a.get_text(" ", strip=True))
        for a in content.find_all("a", href=True)
    ]

    for href, text in links:
        if is_pdf_href(href) and "takvim" in normalize_tr(text):
            return href

    if depth >= DUYURU_MAX_DEPTH:
        return None
    for href, _ in links:
        if "/duyurular/" in urlparse(href).path and href != page_url:
            pdf_url = find_takvim_pdf_url(client, href, depth + 1)
            if pdf_url:
                return pdf_url
    return None


# İME sayfasındaki web sayfası bağlantıları: (adreste geçen parça, gösterilecek ad,
# anahtar kelimeler). Bu bağlantıların görünen metni adresin kendisi olduğu için
# metinden tanınamaz. Anahtar kelimeler liste sorusunu hedefler ("hangi şirketlerde",
# "anlaşmalı firmalar"); tek başına "işletme"/"firma" her İME sorusunda geçtiği için yok.
PAGE_LINK_RULES = [
    (
        "anlasmali-kurulus",
        "Mühendislik Fakültesi Anlaşmalı Kuruluşlar",
        "anlaşmalı, anlasmali, protokollü, protokol yapılan, kuruluşlar, kurumlar, "
        "şirketler, firmalar, işletmeler",
    ),
]


def fetch_template_links(client: httpx.Client) -> list[dict]:
    """İME sayfasından şablon belgelerin (form, rapor, poster, sunum) linklerini bulur."""
    soup = fetch_html(client, IME_PAGE_URL)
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

    seen_urls: set[str] = set()
    for link in soup.find_all("a", href=True):
        text = link.get_text(strip=True)
        text_lower = tr_lower(text)
        href = str(link.get("href") or "")
        full_url = urljoin(IME_PAGE_URL, href)

        # Görünen metni adresin kendisi olan sayfa bağlantıları adresinden tanınır
        page_rule = next((r for r in PAGE_LINK_RULES if r[0] in href.lower()), None)
        if page_rule:
            if full_url not in seen_urls:
                seen_urls.add(full_url)
                templates_found.append(
                    {"name": page_rule[1], "file_path": full_url, "file_format": "LINK",
                     "keywords": page_rule[2]}
                )
            continue

        # Şablon / Form / Sunum bağlantıları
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

    return templates_found


_TR_MONTHS = "Ocak|Şubat|Mart|Nisan|Mayıs|Haziran|Temmuz|Ağustos|Eylül|Ekim|Kasım|Aralık"
# Tek başına tarih olan satır: "04 Aralık 2026", "08 Şubat - 09 Haziran 2027", "( 22.10.2026 )"
DATE_LINE_RE = re.compile(
    rf"^\(?\s*(?:\d{{1,2}}[./]\d{{1,2}}[./]\d{{4}}"
    rf"|\d{{1,2}}\s+(?:{_TR_MONTHS})(?:\s+\d{{4}})?"
    rf"(?:\s*[-–]\s*\d{{1,2}}\s+(?:{_TR_MONTHS}))?(?:\s+\d{{4}})?)\s*\)?$"
)
ACADEMIC_YEAR_RE = re.compile(r"\b(20\d{2})\s*[-–/]\s*(20\d{2})\b")
DEFAULT_ACADEMIC_YEAR = "2025-2026"
EXTRA_CHUNK_SIZE = 500  # Tarih satırından sonra gelen ek bilgi (kontenjan vb.) parça boyutu

# Bazı PDF'lerde Türkçe karakterler hatalı font eşlemesiyle çıkıyor
# (ör. "BALIKESĠR", "ĠġLETMEDE", "baĢvuru").
_PDF_TR_FIXES = str.maketrans({"Ġ": "İ", "ġ": "Ş", "Ģ": "ş"})


def fix_pdf_turkish(text: str) -> str:
    return text.translate(_PDF_TR_FIXES)


def detect_academic_year(text: str) -> str:
    """Metindeki ilk ardışık yıl çiftini (örn. 2025-2026) akademik yıl olarak döndürür."""
    for start, end in ACADEMIC_YEAR_RE.findall(text):
        if int(end) - int(start) == 1:
            return f"{start}-{end}"
    return DEFAULT_ACADEMIC_YEAR


_TABLE_VALUE_RE = re.compile(r"^(?:\d+|-|–)$")


def _is_table_value(line: str) -> bool:
    return _TABLE_VALUE_RE.match(line) is not None


def extract_kontenjan_table(lines: list[str]) -> tuple[list[str], list[str]]:
    """Düzleşmiş kontenjan tablosunu okunur cümlelere çevirir.

    PDF'ten tablo hücreleri satır satır gelir:
        BÖLÜM / KONTENJAN / Normal Öğretim / İkinci Öğretim /
        Bilgisayar Mühendisliği / 40 / - / Makine Mühendisliği / 15 / 15 ...
    Dönüş: (tablo cümleleri, tablo dışında kalan satırlar). Tablo
    bulunamazsa ([], lines) döner.
    """
    norm = [normalize_tr(line) for line in lines]
    try:
        start = norm.index("kontenjan")
    except ValueError:
        return [], lines

    # Sütun başlıkları: arkasından değer gelen ilk satıra (ilk bölüm adı) kadar
    j = start + 1
    columns: list[str] = []
    while j + 1 < len(lines) and not _is_table_value(lines[j + 1]):
        columns.append(lines[j])
        j += 1
    if not columns:
        return [], lines

    rows: list[str] = []
    n = len(columns)
    while j + n < len(lines) and all(_is_table_value(v) for v in lines[j + 1 : j + 1 + n]):
        dept, values = lines[j], lines[j + 1 : j + 1 + n]
        parts = [
            f"{col} kontenjanı yok" if v in ("-", "–") else f"{col} {v} kişi"
            for col, v in zip(columns, values)
        ]
        rows.append(f"{dept} İME kontenjanı: {', '.join(parts)}.")
        j += 1 + n
    if not rows:
        return [], lines

    # Tablo başlığındaki "BÖLÜM" hücresini de tablo kapsamına al
    table_start = start - 1 if start > 0 and norm[start - 1] == "bolum" else start
    return rows, lines[:table_start] + lines[j:]


def _make_chunk(header: str, label: str, body: str) -> dict:
    return {
        "article_no": label[:100],  # article_no sütunu String(100)
        "content": f"{header}\n{body}",
    }


def parse_takvim_chunks(pdf_bytes: bytes) -> tuple[list[dict], str]:
    """İME takvimi PDF'ini her etkinlik + tarihi ayrı bir parça olacak şekilde böler.

    PDF'te etkinlik açıklaması bir veya birkaç satır, ardından tarihi tek satır
    olarak gelir. İlk tarih satırına kadarki kısım (yıl, dönem, yayın tarihi)
    başlık kabul edilip her parçaya bağlam olarak eklenir. Son tarihten sonraki
    metin (kontenjan tablosu, ilgili yönerge maddesi) boyuta göre parçalanır.
    Parçaları ve akademik yılı döndürür.
    """
    return chunk_takvim_text(pdf_text(pdf_bytes))


def chunk_takvim_text(full_text: str) -> tuple[list[dict], str]:
    """parse_takvim_chunks'ın metin kısmı (PDF'siz test edilebilsin diye ayrı)."""
    full_text = fix_pdf_turkish(full_text)
    academic_year = detect_academic_year(full_text)
    lines = [line.strip() for line in full_text.split("\n") if line.strip()]

    header_lines: list[str] = []
    events: list[tuple[str, str]] = []  # (etkinlik, tarih)
    buffer: list[str] = []
    for line in lines:
        if DATE_LINE_RE.match(line):
            if not header_lines:
                header_lines = buffer + [line]
            else:
                events.append((" ".join(buffer), line))
            buffer = []
        elif line.startswith("(") and line.endswith(")") and events and not buffer:
            # Tarihin altındaki açıklama, örn. "(Bahar Yarıyılı Ders Dönemi)"
            event, date = events[-1]
            events[-1] = (event, f"{date} {line}")
        else:
            buffer.append(line)

    header = " ".join(header_lines) or f"İME Takvimi ({academic_year})"
    chunks = [
        _make_chunk(header, f"İME Takvimi - {date}", f"{event}: {date}")
        for event, date in events
        if event
    ]

    # Son tarihten sonra kalan metin: kontenjan tablosu, başvuru şartları vb.
    kontenjan_rows, buffer = extract_kontenjan_table(buffer)
    if kontenjan_rows:
        chunks.append(
            _make_chunk(header, "İME Takvimi - Bölüm Kontenjanları", "\n".join(kontenjan_rows))
        )

    extra_blocks: list[str] = []
    extra: list[str] = []
    for line in buffer:
        extra.append(line)
        if len(" ".join(extra)) >= EXTRA_CHUNK_SIZE:
            extra_blocks.append(" ".join(extra))
            extra = []
    if extra:
        extra_blocks.append(" ".join(extra))
    for i, block in enumerate(extra_blocks, start=1):
        chunks.append(_make_chunk(header, f"İME Takvimi - Ek Bilgi {i}", block))

    return chunks, academic_year


def ingest_all(force: bool = False) -> dict[str, str]:
    """Takvimi duyurulardan, şablonları İME sayfasından çeker; değişenleri kaydeder.

    force=True: PDF değişmemiş olsa da takvimi yeniden parçalayıp kaydeder
    (ayrıştırma kodu değiştiğinde gerekir).
    Dönüş: {"takvim": ..., "sablonlar": ...} durumları. Site erişilemezse istisna
    fırlatır; bulunamayan veya bozuk görünen veride mevcut kayıtlar korunur.
    """
    status = {"takvim": "değişmedi", "sablonlar": "değişmedi"}
    takvim_url = None
    pdf_bytes = b""
    with http_client() as client:
        print("1. Bölüm duyurularında İME takvim duyurusu aranıyor...")
        announcement_url = find_takvim_announcement_url(client)
        if announcement_url:
            print(f"   -> Duyuru bulundu: {announcement_url}")
            takvim_url = find_takvim_pdf_url(client, announcement_url)
            if takvim_url:
                pdf_bytes = download_pdf(client, takvim_url)

        print("2. İME sayfasında şablon belgeler taranıyor...")
        templates_found = fetch_template_links(client)

    db: Session = SessionLocal()
    try:
        # --- A. İME TAKVİMİ AKTARIMI ---
        if takvim_url:
            print(f"3. İME Takvimi PDF'i bulundu: {takvim_url}")
            file_hash = hashlib.sha256(pdf_bytes).hexdigest()
            if find_active_document(db, "takvim", file_hash) and not force:
                print("   -> Akademik Takvim zaten güncel, atlandı (yeniden işlemek için --force).")
            else:
                chunks_data, academic_year = parse_takvim_chunks(pdf_bytes)
                if len(chunks_data) < MIN_TAKVIM_CHUNKS:
                    # PDF biçimi değişmiş olabilir; çalışan takvimi bozma
                    print(
                        f"UYARI: Takvimden yalnızca {len(chunks_data)} parça çıktı; "
                        "mevcut takvim korunuyor."
                    )
                    status["takvim"] = "hata: ayrıştırılamadı"
                else:
                    print(f"   -> Takvim {len(chunks_data)} parçaya ayrıldı, vektörleştiriliyor...")
                    save_document_version(
                        db,
                        doc_type="takvim",
                        title="İME Akademik Takvimi",
                        source_url=takvim_url,
                        pdf_bytes=pdf_bytes,
                        file_hash=file_hash,
                        academic_year=academic_year,
                        chunks=chunks_data,
                    )
                    print("   -> Akademik Takvim veritabanına kaydedildi.")
                    status["takvim"] = "güncellendi"
        else:
            print(
                "UYARI: Duyurularda İME takvim PDF'i bulunamadı; "
                "veritabanındaki mevcut takvim korunuyor."
            )
            status["takvim"] = "hata: bulunamadı"

        # --- B. ŞABLON BELGELERİN AKTARIMI ---
        print(f"4. Şablon belgeler işleniyor ({len(templates_found)} adet bulundu)...")

        def _key(name, path, fmt) -> tuple[str, str, str]:
            return (str(name), str(path), str(fmt))

        current = {_key(t.name, t.file_path, t.file_format) for t in db.query(Template)}
        found = {_key(t["name"], t["file_path"], t["file_format"]) for t in templates_found}

        if not templates_found:
            # Sayfa yapısı değişmiş olabilir; listeyi boşaltmak yerine mevcutları koru
            print("UYARI: Hiç şablon bulunamadı; mevcut şablonlar korunuyor.")
            status["sablonlar"] = "hata: bulunamadı"
        elif found != current:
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
            status["sablonlar"] = "güncellendi"

        db.commit()
        print(f"5. Tüm işlemler tamamlandı: {status}")
        return status
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    ingest_all(force="--force" in sys.argv)
