"""Takvim bulma ve parçalama testleri (ağ ve veritabanı gerektirmez)."""

from app.services.ingest.takvim import (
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

    import app.services.ingest.takvim as ingest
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


def test_fetch_template_links_skips_cooperation_protocol_template(monkeypatch):
    """İşbirliği/protokol şablonu öğrencilere verilmediği için alınmaz."""
    from bs4 import BeautifulSoup

    import app.services.ingest.takvim as ingest

    html = """<main>
      <a href="/uploads/1759926184500.docx">İşletmede Mesleki Eğitim İşbirliği Şablonu</a>
      <a href="/uploads/protokol.docx">İME Protokolü</a>
      <a href="/uploads/rapor.docx">Örnek Final Raporu Şablonu</a>
    </main>"""
    monkeypatch.setattr(ingest, "fetch_html", lambda _c, _u: BeautifulSoup(html, "html.parser"))

    found = ingest.fetch_template_links(None)
    assert [t["name"] for t in found] == ["Örnek Final Raporu Şablonu"]


def test_announcement_date_from_url():
    from datetime import date

    from app.services.ingest.takvim import announcement_date

    url = "https://ceng.balikesir.edu.tr/duyurular/isletmede-mesleki-egitim-takvimi-uzatildi-202612031416"
    assert announcement_date(url) == date(2026, 12, 3)
    assert announcement_date("https://ceng.balikesir.edu.tr/duyurular/takvim") is None


def test_find_takvim_announcement_scans_past_page_three_and_stops_at_end(monkeypatch):
    """Takvim duyurusu listede aşağı düşse de bulunur; liste bitince tarama durur."""
    from bs4 import BeautifulSoup

    import app.services.ingest.takvim as ingest

    pages = {
        n: f'<a href="duyurular/sinav-programi-{n}">Sınav Programı {n}</a>' for n in range(1, 6)
    }
    pages[6] = '<a href="duyurular/ime-takvim-202611051000">İşletmede Mesleki Eğitim (İME) Takvim ve Kontenjanları</a>'
    requested = []

    def fake_fetch(_client, url):
        n = int(url.split("page=")[1]) if "page=" in url else 1
        requested.append(n)
        return BeautifulSoup(pages.get(n, "<p>Duyuru yok</p>"), "html.parser")

    monkeypatch.setattr(ingest, "fetch_html", fake_fetch)
    assert ingest.find_takvim_announcement_url(None).endswith("ime-takvim-202611051000")
    assert requested == [1, 2, 3, 4, 5, 6]

    del pages[6]
    requested.clear()
    assert ingest.find_takvim_announcement_url(None) is None
    assert requested == [1, 2, 3, 4, 5, 6]  # 6. sayfa boş: liste bitti, 7-10 istenmez


def test_older_takvim_does_not_replace_active_one():
    from datetime import date
    from types import SimpleNamespace

    from app.services.ingest.takvim import is_older_than_active

    def db_with(active):
        chain = SimpleNamespace()
        chain.filter = lambda *a: chain
        chain.order_by = lambda *a: chain
        chain.first = lambda: active
        return SimpleNamespace(query=lambda _m: chain)

    active = SimpleNamespace(published_at=date(2026, 11, 5), academic_year="2026-2027")
    assert is_older_than_active(db_with(active), date(2025, 11, 7), "2025-2026")
    assert not is_older_than_active(db_with(active), date(2026, 12, 3), "2026-2027")  # uzatma duyurusu
    # Tarih bilinmiyorsa akademik yıla bakılır
    no_date = SimpleNamespace(published_at=None, academic_year="2026-2027")
    assert is_older_than_active(db_with(no_date), None, "2025-2026")
    assert not is_older_than_active(db_with(no_date), None, "2026-2027")
    assert not is_older_than_active(db_with(None), date(2025, 1, 1), "2024-2025")  # kayıtlı takvim yok


def test_fetch_application_form_takes_only_the_form(monkeypatch):
    """Fakülte sayfasından yalnızca başvuru formu alınır; yönerge, takvim, karar alınmaz."""
    from bs4 import BeautifulSoup

    import app.services.ingest.takvim as ingest

    html = """<main>
      <a href="https://x/uploads/takvim.pdf">İşletmede Mesleki Eğitim (İME) Takvimi</a>
      <a href="https://x/uploads/1761205886840.docx">İşletmede Mesleki Eğitim (İME) Başvuru Formu</a>
      <a href="https://x/uploads/yonerge.pdf">İşletmede Mesleki Eğitim (İME) Yönergesi</a>
    </main>"""
    monkeypatch.setattr(ingest, "fetch_html", lambda _c, _u: BeautifulSoup(html, "html.parser"))
    form = ingest.fetch_application_form(None)
    assert form == {
        "name": "İME Başvuru Formu",
        "file_path": "https://x/uploads/1761205886840.docx",
        "file_format": "DOCX",
        "keywords": "başvuru form, basvuru form",
    }


def test_fetch_application_form_none_when_missing(monkeypatch):
    from bs4 import BeautifulSoup

    import app.services.ingest.takvim as ingest

    monkeypatch.setattr(ingest, "fetch_html", lambda _c, _u: BeautifulSoup("<a href='/a.pdf'>Yönerge</a>", "html.parser"))
    assert ingest.fetch_application_form(None) is None
