"""Soru-cevap biçimindeki bölüm duyurusunun parçalanması ve güncellik notu."""

from datetime import date
from types import SimpleNamespace

from app.services.faq_service import categorize
from app.services.ingest.duyuru import academic_year_of, chunk_duyuru_text
from app.services.rag_service import (
    announcement_note,
    build_citation,
    is_cited_in,
    remove_citation,
)

SAMPLE = """Bitirme Projesi ve İME Projesi Poster Sunumu / Final Dosyası
Hakkında Sık Sorulan Sorular
Değerli öğrencilerimiz,
aşağıdaki bilgilendirme hazırlanmıştır.
A. Ortak Sorular
1. Dosya hangi formatta teslim edilmelidir?
Final dosyasının PDF formatında teslim edilmesi önerilir.
2.
Poster üzerinde proje ID'si yer almalı mı?
Evet. Proje ID'si poster üzerinde yer almalıdır.
3. Jüri değerlendirmesi hangi kriterlere göre yapılacaktır?
Jüri üyeleri şu kriterlere göre değerlendirecektir:
1. Özgünlük
2. Yaygın Etki
B. İME Projesine Özel Sorular
4. Elektronik imza kullanılabilir mi?
Esas olan ıslak imza ve kaşedir.
"""


def test_chunk_duyuru_text_splits_numbered_questions():
    title, chunks = chunk_duyuru_text(SAMPLE, date(2026, 6, 13))
    assert title == "Bitirme Projesi ve İME Projesi Poster Sunumu / Final Dosyası Hakkında Sık Sorulan Sorular"
    assert [c["article_no"] for c in chunks] == ["Soru 1", "Soru 2", "Soru 3", "Soru 4"]
    # Numara ayrı satırdaysa soru bir sonraki satırdan alınır
    assert "Soru: Poster üzerinde proje ID'si yer almalı mı?" in chunks[1]["content"]
    # Cevabın içindeki numaralı liste yeni soru sanılmaz; maddeler ayrı satırda kalır
    assert "değerlendirecektir:\n1. Özgünlük\n2. Yaygın Etki" in chunks[2]["content"]
    # Başlıkta tarih ve bölüm adı bağlam olarak yer alır
    assert chunks[3]["content"].startswith(
        "13.06.2026 tarihli bölüm duyurusu - Bitirme Projesi"
    )
    assert "(İME Projesine Özel Sorular)" in chunks[3]["content"]
    assert "(Ortak Sorular)" in chunks[0]["content"]


def test_academic_year_of():
    assert academic_year_of(date(2026, 6, 13)) == "2025-2026"
    assert academic_year_of(date(2026, 10, 1)) == "2026-2027"


def test_build_citation_duyuru():
    doc = SimpleNamespace(doc_type="duyuru", published_at=date(2026, 6, 13), title="Poster SSS")
    chunk = SimpleNamespace(document=doc, article_no="Soru 4", content="")
    citation, key = build_citation(chunk)
    assert citation == "13.06.2026 tarihli bölüm duyurusu"
    assert is_cited_in(key, "Islak imza gerekir. (13.06.2026 tarihli bölüm duyurusu)")
    assert not is_cited_in(key, "Islak imza gerekir. (İME Uygulama Yönergesi, Madde 9)")


def test_announcement_note_warns_only_for_old_announcements():
    published = date(2026, 6, 13)
    # 18 gün: güncel; yalnızca kaynak notu
    assert announcement_note(published, today=date(2026, 7, 1)) == (
        "Not: Bu bilgi 13.06.2026 tarihli bölüm duyurusundan alınmıştır."
    )
    note = announcement_note(published, today=date(2026, 12, 4))  # 174 gün: eski
    assert "13.06.2026 tarihli bölüm duyurusundan" in note
    assert "güncelliğini yitirmiş olabilir" in note
    assert "https://ceng.balikesir.edu.tr/duyurular" in note


def test_remove_citation_drops_only_the_announcement():
    key = "13.06.2026 tarihli"
    # Yalnızca duyuru: parantez ve önceki boşluk gider
    assert remove_citation(
        "Islak imza gerekir. (13.06.2026 tarihli bölüm duyurusu)", key
    ) == "Islak imza gerekir."
    # Liste sonrası ayrı satırdaki kaynak: satır gider
    assert remove_citation(
        "Kriterler:\n- Özgünlük\n- Yaygın Etki\n(13.06.2026 tarihli bölüm duyurusu)", key
    ) == "Kriterler:\n- Özgünlük\n- Yaygın Etki"
    # Birden fazla kaynak: yalnızca duyuru çıkar, iç içe parantez bozulmaz
    assert remove_citation(
        "Evet. (İME Uygulama Yönergesi, Madde 11(2); 13.06.2026 tarihli bölüm duyurusu)", key
    ) == "Evet. (İME Uygulama Yönergesi, Madde 11(2))"
    # Kaynak olmayan parantezlere dokunulmaz
    assert remove_citation("Tüm dersler (stajlar dahil) tamamlanmalı.", key) == (
        "Tüm dersler (stajlar dahil) tamamlanmalı."
    )


def test_categorize_duyuru_question_by_topic():
    assert categorize("Poster dosyası kaç sayfa olmalı?") == "Rapor, Sunum ve Değerlendirme"
