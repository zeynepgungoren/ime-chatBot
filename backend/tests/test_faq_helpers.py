"""SSS yardımcılarının testleri (dil modeli ve veritabanı gerektirmez)."""

from types import SimpleNamespace

from app.services.faq_service import (
    _normalize_question,
    categorize,
    is_publishable,
    is_stale,
    mask_personal_data,
)


def test_mask_personal_data():
    text = "Ben 201813709012 numaralı öğrenciyim, mail: ayse@ogr.balikesir.edu.tr tel 0532 123 45 67"
    masked = mask_personal_data(text)
    assert "201813709012" not in masked
    assert "ayse@" not in masked
    assert "0532" not in masked
    assert masked.count("[gizlendi]") == 3


def test_mask_personal_data_keeps_dates_and_short_numbers():
    text = "31.12.2026 tarihine kadar, AGNO 2.5, 40 kişi"
    assert mask_personal_data(text) == text


def test_is_publishable():
    tpl = [{"file_path": "https://x/rapor.docx"}]
    assert is_publishable("cevap (Madde 9)", ["İME Uygulama Yönergesi, Madde 9"], [])
    assert is_publishable("Şablon: https://x/rapor.docx", [], tpl)
    # "hüküm yok" cevabında kaynak boştur; şablon eşleşse bile bağlantı yoksa yayınlanmaz
    assert not is_publishable("Bu konuda hüküm bulunmamaktadır.", [], tpl)


def test_categorize_uses_primary_source():
    assert categorize(["İME Uygulama Yönergesi, Madde 11(2)-c", "2026-2027 Bahar İME Takvimi"], []) == "Yönerge"
    assert categorize(["2026-2027 Bahar İME Takvimi"], []) == "Takvim"
    assert categorize([], [{"file_path": "x"}]) == "Belgeler"
    assert categorize([], []) == "Genel"


def test_normalize_question():
    assert _normalize_question("İME'ye  başvuru?") == _normalize_question("ime ye başvuru")


def test_is_stale():
    item = SimpleNamespace(source_document_ids=[4], answer="… (2026-2027 Bahar İME Takvimi)")
    assert not is_stale(item, active_doc_ids={4, 6}, template_paths=set())
    assert is_stale(item, active_doc_ids={5, 6}, template_paths=set())  # takvim değişti

    tpl_item = SimpleNamespace(source_document_ids=None, answer="İndirin: https://x/rapor.docx.")
    assert not is_stale(tpl_item, set(), {"https://x/rapor.docx"})
    assert is_stale(tpl_item, set(), {"https://x/yeni-rapor.docx"})  # bağlantı kalktı
