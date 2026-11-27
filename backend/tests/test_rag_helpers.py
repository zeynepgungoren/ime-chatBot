"""Kaynak gösterme ve şablon eşleştirme yardımcılarının testleri."""

from types import SimpleNamespace

from app.services.rag_service import _keyword_in_query, build_citation, is_cited_in


def _chunk(doc_type: str, article_no: str, content: str = "", year: str = "2026-2027"):
    doc = SimpleNamespace(doc_type=doc_type, academic_year=year, title="İME Uygulama Yönergesi")
    return SimpleNamespace(document=doc, article_no=article_no, content=content)


def test_build_citation_yonerge():
    assert build_citation(_chunk("yonerge", "Madde 11(2)-c")) == (
        "İME Uygulama Yönergesi, Madde 11(2)-c",
        "Madde 11(2)-c",
    )
    # Eski yazım "MADDE 4" de "Madde 4" olarak gösterilir
    assert build_citation(_chunk("yonerge", "MADDE 4"))[0] == "İME Uygulama Yönergesi, Madde 4"


def test_build_citation_takvim_uses_year_and_term():
    chunk = _chunk("takvim", "İME Takvimi - 31 Aralık 2026", "... BAHAR YARIYILI ...")
    assert build_citation(chunk) == ("2026-2027 Bahar İME Takvimi", "İME Takvimi")


def test_is_cited_in_tolerates_formatting():
    assert is_cited_in("Madde 11(2)-c", "… gerekir. (İME Uygulama Yönergesi, Madde 11 (2)-c)")
    assert is_cited_in("Madde 11(2)-c", "MADDE 11/2-c uyarınca")
    assert is_cited_in("İME Takvimi", "(2026‑2027 Bahar İME Takvimi)")  # U+2011 tire


def test_is_cited_in_does_not_confuse_numbers():
    assert not is_cited_in("Madde 1", "(İME Uygulama Yönergesi, Madde 11(1)-a)")
    assert not is_cited_in("Madde 11(1)-c", "Madde 11(2)-c")


def test_keyword_in_query_matches_word_prefix_only():
    assert _keyword_in_query("rapor", "final raporu nerede")  # Türkçe ek
    assert not _keyword_in_query("imza", "kimza")  # kelime ortası
