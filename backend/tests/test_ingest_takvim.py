"""Takvim bulma ve parçalama testleri (ağ ve veritabanı gerektirmez)."""

from app.scripts.ingest_takvim_templates import (
    DATE_LINE_RE,
    chunk_takvim_text,
    detect_academic_year,
    extract_kontenjan_table,
    fix_pdf_turkish,
    is_ime_takvim_title,
    is_pdf_href,
    normalize_tr,
)

# Gerçek 2026-2027 Bahar takvim PDF'inden çıkan metnin kısaltılmışı (bozuk glifler dahil)
TAKVIM_TEXT = """T.C.
BALIKESĠR ÜNĠVERSĠTESĠ
MÜHENDĠSLĠK FAKÜLTESĠ
2026-2027 EĞĠTĠM-ÖĞRETĠM YILI BAHAR YARIYILI
ĠġLETMEDE MESLEKĠ EĞĠTĠM (ĠME) TAKVĠMĠ
( 22.10.2026 )
ĠME Yapılacak Tarihler
08 ġubat - 09 Haziran 2027
(Bahar Yarıyılı Ders Dönemi)
İME Yapılacak İşletmenin Bölüm Onayına Sunulması
için Son Tarih
04 Aralık 2026
İşyerinden İME Kabul Onayı Alma ve İME Başvuru
Formunu Bölüme Teslim için Son Tarih
31 Aralık 2026
BÖLÜM
KONTENJAN
Normal Öğretim
İkinci Öğretim
Bilgisayar Mühendisliği
40
-
Makine Mühendisliği
15
15
Madde 11 – (2) ĠME uygulamasına baĢvuracak öğrenciler için aranan Ģartlar Ģunlardır:
c) İME’ye başvuracak öğrencinin AGNO’su en düşük 2.5 olmalıdır.
"""


def test_normalize_tr_handles_dotted_capital_i():
    # str.lower() "İ"yi "i̇" yapar; "TAKVİM" yine de "takvim" ile eşleşmeli
    assert "takvim" in normalize_tr("AKADEMİK TAKVİM")
    assert normalize_tr("İŞLETMEDE MESLEKİ EĞİTİM") == "isletmede mesleki egitim"


def test_is_ime_takvim_title():
    assert is_ime_takvim_title("İşletmede Mesleki Eğitim (İME) Takvim ve Kontenjanları Belirlendi")
    assert is_ime_takvim_title("İME TAKVİMİ")
    assert not is_ime_takvim_title("Akademik Takvim")  # genel takvim, İME değil
    assert not is_ime_takvim_title("İME Başvuru Formu")


def test_is_pdf_href_ignores_query_string():
    assert is_pdf_href("https://x.edu.tr/uploads/1.pdf?v=2")
    assert not is_pdf_href("https://x.edu.tr/uploads/1.docx")


def test_fix_pdf_turkish():
    assert fix_pdf_turkish("BALIKESĠR ĠġLETMEDE baĢvuru") == "BALIKESİR İŞLETMEDE başvuru"


def test_date_line_regex():
    for line in ["04 Aralık 2026", "08 Şubat - 09 Haziran 2027", "( 22.10.2026 )", "1 Ocak"]:
        assert DATE_LINE_RE.match(line), line
    for line in ["için Son Tarih", "Bilgisayar Mühendisliği", "40"]:
        assert not DATE_LINE_RE.match(line), line


def test_detect_academic_year():
    assert detect_academic_year("2026-2027 EĞİTİM-ÖĞRETİM YILI") == "2026-2027"
    assert detect_academic_year("2026 - 2027") == "2026-2027"
    assert detect_academic_year("1999-2030 arası") == "2025-2026"  # ardışık değil -> varsayılan


def test_extract_kontenjan_table():
    lines = ["BÖLÜM", "KONTENJAN", "Normal Öğretim", "İkinci Öğretim",
             "Bilgisayar Mühendisliği", "40", "-", "Makine Mühendisliği", "15", "15",
             "Sonraki metin"]
    rows, rest = extract_kontenjan_table(lines)
    assert rows == [
        "Bilgisayar Mühendisliği İME kontenjanı: Normal Öğretim 40 kişi, İkinci Öğretim kontenjanı yok.",
        "Makine Mühendisliği İME kontenjanı: Normal Öğretim 15 kişi, İkinci Öğretim 15 kişi.",
    ]
    assert rest == ["Sonraki metin"]


def test_extract_kontenjan_table_without_table():
    lines = ["Bir satır", "Başka satır"]
    assert extract_kontenjan_table(lines) == ([], lines)


def test_chunk_takvim_text():
    chunks, year = chunk_takvim_text(TAKVIM_TEXT)
    assert year == "2026-2027"
    by_label = {c["article_no"]: c["content"] for c in chunks}

    # Her etkinlik tarihiyle tek parça; dönem açıklaması tarihe eklenir
    assert "İME Takvimi - 04 Aralık 2026" in by_label
    assert by_label["İME Takvimi - 31 Aralık 2026"].endswith(
        "İşyerinden İME Kabul Onayı Alma ve İME Başvuru Formunu Bölüme Teslim için Son Tarih: 31 Aralık 2026"
    )
    assert "İME Takvimi - 08 Şubat - 09 Haziran 2027 (Bahar Yarıyılı Ders Dönemi)" in by_label

    # Başlık (yıl, dönem) bağlam olarak her parçada ve glifler düzeltilmiş
    assert all("2026-2027 EĞİTİM-ÖĞRETİM YILI BAHAR YARIYILI" in c["content"] for c in chunks)
    assert all("Ġ" not in c["content"] for c in chunks)

    # Kontenjan tablosu okunur satırlar; tablonun ardından gelen metin ek bilgi
    assert "Bilgisayar Mühendisliği İME kontenjanı: Normal Öğretim 40 kişi" in by_label[
        "İME Takvimi - Bölüm Kontenjanları"
    ]
    assert "AGNO’su en düşük 2.5" in by_label["İME Takvimi - Ek Bilgi 1"]


def test_fetch_template_links_finds_partner_companies_page(monkeypatch):
    """Görünen metni adresin kendisi olan "anlaşmalı kuruluşlar" bağlantısı alınır."""
    from bs4 import BeautifulSoup

    import app.scripts.ingest_takvim_templates as ingest
    from app.services.rag_service import _keyword_in_query, tr_lower

    html = """<main>
      <p>Anlaşmalı kurumlar için sayfadan takip edebilirsiniz.
         <a href="https://mf.balikesir.edu.tr/anlasmali-kuruluslar">https://mf.balikesir.edu.tr/anlasmali-kuruluslar</a></p>
      <a href="/uploads/rapor.docx">Örnek Final Raporu Şablonu</a>
    </main>"""
    monkeypatch.setattr(ingest, "fetch_html", lambda _c, _u: BeautifulSoup(html, "html.parser"))

    found = ingest.fetch_template_links(None)
    partner = next(t for t in found if "anlasmali" in t["file_path"])
    assert partner["name"] == "Mühendislik Fakültesi Anlaşmalı Kuruluşlar"
    assert partner["file_format"] == "LINK"
    assert len(found) == 2  # rapor şablonu da hâlâ bulunur

    keywords = [k.strip() for k in partner["keywords"].split(",")]
    for question in ("İME için anlaşmalı şirketler hangileri?", "Hangi firmalarda İME yapabilirim?"):
        assert any(_keyword_in_query(k, tr_lower(question)) for k in keywords), question
    # Genel bir işletme sorusu bu bağlantıyı getirmemeli
    assert not any(_keyword_in_query(k, tr_lower("İşletme öğrenciyi takip etmek zorunda mı?")) for k in keywords)
