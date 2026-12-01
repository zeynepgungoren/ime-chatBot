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


LINKS = [
    {"id": "belge-6", "name": "İME Uygulama Yönergesi", "file_path": "https://x/yonerge.pdf",
     "file_format": "PDF", "doc_type": "yonerge"},
    {"id": "belge-5", "name": "İME Takvimi", "file_path": "https://x/takvim.pdf",
     "file_format": "PDF", "doc_type": "takvim"},
]


def _requested(question):
    from app.services.rag_service import find_requested_documents

    return [d["file_path"] for d in find_requested_documents(question, LINKS)]


def test_requested_documents_when_link_is_asked():
    assert _requested("İME yönergesinin PDF'i nerede?") == ["https://x/yonerge.pdf"]
    assert _requested("Yönerge linkini atar mısın") == ["https://x/yonerge.pdf"]
    assert _requested("takvimi nereden indirebilirim") == ["https://x/takvim.pdf"]
    assert _requested("yönerge ve takvim bağlantıları") == ["https://x/yonerge.pdf", "https://x/takvim.pdf"]
    # "doc_type" iç alandır, karta gitmez
    from app.services.rag_service import find_requested_documents
    assert "doc_type" not in find_requested_documents("yönerge pdf", LINKS)[0]


def test_no_document_card_for_ordinary_questions():
    assert _requested("Takvime göre başvuru ne zaman?") == []
    assert _requested("Yönergeye göre devamsızlık sınırı kaç gün?") == []
    assert _requested("final raporu şablonu nerede?") == []  # belge adı geçmiyor


def test_requested_documents_with_capital_turkish_i():
    """Soru "İ" ile başlasa da eşleşmeli ("İndir" -> "indir")."""
    from app.services.rag_service import find_requested_documents, tr_lower

    assert tr_lower("İşbirliği PROTOKOLÜ") == "işbirliği protokolü"
    links = [{"id": "belge-1", "name": "Yönerge", "file_path": "https://x/y.pdf",
              "file_format": "PDF", "doc_type": "yonerge"}]
    assert [d["id"] for d in find_requested_documents("YÖNERGEYİ İNDİR", links)] == ["belge-1"]
