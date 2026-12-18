from bs4 import BeautifulSoup

from app.services.ingest.sss import chunk_sss_text, find_sss_pdf_url

SAMPLE = """BAUN İŞLETMELERDE MESLEKİ EĞİTİM
(İME / 7+1) SIK SORULAN SORULAR

1. İME (7+1) nedir?
İME, Mühendislik Fakültesi öğrencilerinin 8. yarıyılda bir işletmede tam zamanlı olarak
mesleki uygulama yapmasını sağlayan eğitim modelidir (MADDE 1, 11).

2. Kimler İME’ye başvurabilir?
Başvuru şartları:
●​ AGNO ≥ 2.50,​
●​ Disiplin cezası almamış olmak.​
(MADDE 11, 2. fıkra)

3. İME için yeterli yer bulamazsam ne yapmalıyım?
Öğrencinin izlemesi gereken süreç:
1.​ Önce kendi bulduğu işletmelerle başvurmayı dener.
2.​ Yer bulamayan öğrenciler BİMEK’e durumu bildirir.

4. Sigorta ne zaman yapılır?
Öğrencinin İME kabul formu işletme tarafından onaylandıktan sonra sigorta işlemleri
Dekanlık tarafından otomatik olarak başlatılır (MADDE 6-c).
"""


def test_chunk_sss_text_splits_questions_and_keeps_lists():
    chunks = chunk_sss_text(SAMPLE)
    assert [c["article_no"] for c in chunks] == ["Soru 1", "Soru 2", "Soru 3", "Soru 4"]
    assert chunks[0]["content"].startswith(
        "İME Sıkça Sorulan Sorular (bölüm web sayfası) - Soru 1:\nSoru: İME (7+1) nedir?\nCevap: İME,")
    # PDF'in kırdığı satır birleşir
    assert "tam zamanlı olarak mesleki uygulama" in chunks[0]["content"]
    # Madde işaretleri "- " olur, görünmez karakterler temizlenir
    assert "\n- AGNO ≥ 2.50," in chunks[1]["content"] and "​" not in chunks[1]["content"]
    # Cevaptaki numaralı liste yeni soru sayılmaz
    assert "1. Önce kendi bulduğu" in chunks[2]["content"]
    assert "2. Yer bulamayan" in chunks[2]["content"]
    assert "Dekanlık tarafından otomatik" in chunks[3]["content"]


def test_find_sss_pdf_url():
    soup = BeautifulSoup(
        '<a href="https://x/uploads/1.pdf">İME Yönergesi</a>'
        '<a href="https://baunwebapi.balikesir.edu.tr/uploads/1765445344295.pdf">'
        "Sıkça Sorulan Sorular (SSS)</a>",
        "html.parser",
    )
    assert find_sss_pdf_url(soup) == "https://baunwebapi.balikesir.edu.tr/uploads/1765445344295.pdf"
    assert find_sss_pdf_url(BeautifulSoup("<a href='/a.pdf'>Takvim</a>", "html.parser")) is None
