"""Kaynak gösterme ve şablon eşleştirme yardımcılarının testleri."""

from types import SimpleNamespace

from app.services.rag_service import _keyword_in_query, build_citation, is_cited_in
import app.services.rag_service as rag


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


def test_build_citation_bolum_sss():
    chunk = _chunk("sss", "Soru 5", "İME Sıkça Sorulan Sorular (bölüm web sayfası) - Soru 5: ...")
    assert build_citation(chunk) == ("İME Sıkça Sorulan Sorular", "İME Sıkça Sorulan Sorular")
    assert is_cited_in("İME Sıkça Sorulan Sorular", "… zorunda değildir. (İME Sıkça Sorulan Sorular)")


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


def test_find_matching_templates_only_when_template_is_requested():
    """Şablon kartı yalnızca şablonun kendisi istendiğinde; anlaşmalı kuruluşlar
    sayfası ise liste sorusunun cevabı olduğu için istek kelimesi aranmadan döner."""
    from app.services import rag_service

    templates = [
        SimpleNamespace(id=1, name="Örnek Final Raporu Şablonu", file_path="r.docx",
                        file_format="DOCX", keywords="rapor, final raporu, yazım, şablon, format"),
        SimpleNamespace(id=2, name="Örnek Final Poster Şablonu", file_path="p", file_format="LINK",
                        keywords="poster, sunum, jüri, görsel, şablon"),
        SimpleNamespace(id=3, name="Mühendislik Fakültesi Anlaşmalı Kuruluşlar", file_path="a",
                        file_format="LINK", keywords="anlaşmalı, şirketler, firmalar"),
        SimpleNamespace(id=4, name="İME Başvuru Formu", file_path="f.docx",
                        file_format="DOCX", keywords="başvuru form, basvuru form"),
    ]
    db = SimpleNamespace(query=lambda _model: SimpleNamespace(all=lambda: templates))

    def names(q):
        return [t["name"] for t in rag_service.find_matching_templates(db, q)]

    assert names("İME final raporunu elden mi teslim edeceğim?") == []
    assert names("Poster hangi boyutta basılacak?") == []
    assert names("Final raporu şablonu nerede?") == ["Örnek Final Raporu Şablonu"]
    assert names("Poster için örnek var mı?") == ["Örnek Final Poster Şablonu"]
    assert names("Hangi firmalarda İME yapabilirim?") == ["Mühendislik Fakültesi Anlaşmalı Kuruluşlar"]
    # Başvuru formu, şablon istenmese de form geçen her soruda gösterilir
    assert names("Başvuru formunu ne zamana teslim etmeliyim?") == ["İME Başvuru Formu"]
    assert names("başvuru formu") == ["İME Başvuru Formu"]
    assert names("İME başvurusu için AGNO şartı nedir?") == []


def test_commission_answers_only_for_the_same_question(monkeypatch):
    from types import SimpleNamespace

    import app.services.rag_service as rs

    abroad = SimpleNamespace(question="İME yurt dışında yapılabilir mi?", answer="Hayır.")
    salary = SimpleNamespace(question="İME ücretini okul mu öder?", answer="Hayır.")
    monkeypatch.setattr(rs, "_commission_candidates", lambda db, vec: [abroad, salary])
    asked = []

    def judge(question, candidates):
        asked.append((question, candidates))
        return [0] if question.startswith("Yurt dışında") else []

    monkeypatch.setattr(rs, "find_same_questions", judge)
    # "Balıkesir dışında" yurt dışı değildir: benzer bulunsa da bağlama girmez
    assert rs.find_commission_answers(None, [0.0], "Balıkesir dışında İME yapabilir miyim?") == []
    assert rs.find_commission_answers(None, [0.0], "Yurt dışında İME yapabilir miyim?") == [abroad]
    assert asked[0][1] == ["İME yurt dışında yapılabilir mi?", "İME ücretini okul mu öder?"]

    def down(*a):
        raise RuntimeError("Groq yok")

    monkeypatch.setattr(rs, "find_same_questions", down)  # karar verilemezse kullanılmaz
    assert rs.find_commission_answers(None, [0.0], "Yurt dışında İME yapabilir miyim?") == []


# ------------------------------------------------------------ karma arama


def test_keyword_query_uses_prefixes_and_drops_stopwords():
    from app.services.rag_service import keyword_query

    assert keyword_query("İME başvuru formunu ne zaman teslim etmeliyim?") == "başvu:* | formu:* | tesli:* | etmel:*"
    # Türkçe büyük harfler doğru küçülür (I -> ı, İ -> i)
    assert keyword_query("ŞARTLARI İŞLETME") == "şartl:* | işlet:*"


def test_keyword_query_empty_when_only_stopwords():
    from app.services.rag_service import keyword_query

    assert keyword_query("ne zaman mı?") is None


def test_keyword_query_cannot_inject_tsquery_syntax():
    from app.services.rag_service import keyword_query

    assert keyword_query("form' & !(teslim) | :*") == "form:* | tesli:*"


def test_fuse_rankings_prefers_items_found_by_both():
    from app.services.rag_service import fuse_rankings

    by_meaning = [1, 2, 3]
    by_keyword = [3, 4]
    order = fuse_rankings(by_meaning, by_keyword)
    assert order[0] == 3  # iki aramada da çıkan öne geçer
    assert set(order) == {1, 2, 3, 4}


def test_split_questions():
    from app.services.rag_service import split_questions

    assert split_questions("Başvuru ne zaman?\n- Şablon nerede?\n") == ["Başvuru ne zaman?", "Şablon nerede?"]
    assert split_questions("AGNO kaç?") == ["AGNO kaç?"]


def test_multi_part_question_gets_chunks_from_each_part(monkeypatch):
    from types import SimpleNamespace

    from app.services import rag_service as rs

    found = {"A?": [SimpleNamespace(id=i) for i in (1, 2, 3)], "B?": [SimpleNamespace(id=i) for i in (9, 2, 8)]}
    monkeypatch.setattr(rs, "retrieve_relevant_chunks", lambda db, q, **kw: found[q])
    ids = [c.id for c in rs.retrieve_for_question(None, "A?\nB?", [0.0])]
    assert ids[:2] == [1, 9]  # her sorunun en iyi parçası başta
    assert ids == [1, 9, 2, 3, 8]


FORM_URL = "https://baunwebapi.balikesir.edu.tr/uploads/1761205886840.docx"
LIST_URL = "https://mf.balikesir.edu.tr/anlasmali-kuruluslar"
GUIDE_URL = "https://baunwebapi.balikesir.edu.tr/uploads/1750249741631.pdf"


def test_strip_links_removes_url_but_keeps_sentence_and_citation():
    answer = (
        "İME Başvuru Formu'nu aşağıdaki bağlantıdan indirebilirsiniz: "
        f"{FORM_URL}  \n(İME web sayfası)"
    )
    assert rag.strip_links(answer, [FORM_URL]) == (
        "İME Başvuru Formu'nu aşağıdaki bağlantıdan indirebilirsiniz (İME web sayfası)"
    )


def test_strip_links_drops_label_only_bullet_and_markdown_link():
    answer = (
        "Listeye Anlaşmalı Kuruluşlar sayfasından ulaşabilirsiniz.\n\n"
        f"- Anlaşmalı şirketlerin listesi: {LIST_URL} (İME web sayfası)\n"
        "- İşyerini kendiniz bulabilirsiniz (İME Uygulama Yönergesi, Madde 11)"
    )
    assert rag.strip_links(answer, [LIST_URL]) == (
        "Listeye Anlaşmalı Kuruluşlar sayfasından ulaşabilirsiniz.\n\n"
        "- İşyerini kendiniz bulabilirsiniz (İME Uygulama Yönergesi, Madde 11)"
    )
    assert rag.strip_links(f"Listeye [buradan]({LIST_URL}) bakın.", [LIST_URL]) == "Listeye buradan bakın."
    # Adres çıkınca yarım kalan "şu adresten" kalıpları düzeltilir
    assert rag.strip_links(f"Form şu adresten indirilebilir: {FORM_URL}", [FORM_URL]) == (
        "Form aşağıdaki bağlantıdan indirilebilir")
    assert rag.strip_links(f"Bu sayfaya {LIST_URL} adresinden ulaşabilirsiniz.", [LIST_URL]) == (
        "Bu sayfaya aşağıdaki bağlantıdan ulaşabilirsiniz.")


def test_linked_web_items_matches_by_name_without_url():
    form = {"name": "İME Başvuru Formu", "file_path": FORM_URL, "file_format": "DOCX"}
    other = {"name": "Örnek Final Poster Şablonu", "file_path": "https://docs.google.com/x",
             "file_format": "LINK"}
    answer = "İME Başvuru Formu'nu aşağıdaki bağlantıdan indirebilirsiniz."
    assert rag.linked_web_items(answer, [form, other]) == [form]


def test_present_answer_moves_links_to_cards_and_keeps_pdf_in_text():
    form = {"name": "İME Başvuru Formu", "file_path": FORM_URL, "file_format": "DOCX"}
    guide = {"name": "İME Uygulama Yönergesi", "file_path": GUIDE_URL, "file_format": "PDF"}
    answer = f"Form: {FORM_URL} (İME web sayfası). Yönerge: {GUIDE_URL}"
    linked = rag.linked_web_items(answer, [form, {**guide, "doc_type": "yonerge"}])
    assert linked == [form]  # PDF kart olarak gösterilmez, adresi metinde kalır

    result = {"answer": answer, "sources": [], "templates": [], "source_document_ids": [],
              "linked_templates": linked}
    shown = rag.present_answer(result)
    assert FORM_URL not in shown["answer"] and GUIDE_URL in shown["answer"]
    assert shown["templates"] == [form] and "linked_templates" not in shown
    assert result["answer"] == answer  # kayıt (SSS) adresli metni kullanır

    # Kart zaten varsa ikinci kez eklenmez
    assert rag.present_answer({**result, "templates": [form]})["templates"] == [form]


def test_rewrite_question_ignores_echo_word(monkeypatch):
    # Küçük modeller "soruyu aynen yaz" talimatına soru yerine "AYNEN" diye cevap verebiliyor
    monkeypatch.setattr(rag, "complete", lambda *_a, **_k: "AYNEN")
    assert rag.rewrite_question("İME başvurusu ne zaman yapılır?", []) == "İME başvurusu ne zaman yapılır?"
    monkeypatch.setattr(rag, "complete", lambda *_a, **_k: "İME kontenjanı kaç kişidir?")
    assert rag.rewrite_question("kontenjan", []) == "İME kontenjanı kaç kişidir?"


def test_rewrite_question_keeps_student_numbers(monkeypatch):
    # 19.12.2026 bot testi: düzeltme "AGNO'm 2.45" bilgisini silmiş, bot öğrencinin
    # başvuramayacağını söyleyememişti. Silinen sayı varsa özgün soru da gider.
    question = "AGNO'm 2.45, bütün derslerimi de verdim. İME'ye başvurabilir miyim?"
    monkeypatch.setattr(rag, "complete", lambda *_a, **_k: "İME'ye başvurabilir miyim?")
    out = rag.rewrite_question(question, [])
    assert out.startswith("İME'ye başvurabilir miyim?") and "2.45" in out and "\n" not in out


def test_rewrite_question_number_check_ignores_decimal_separator(monkeypatch):
    # Sayı korunduysa (virgül/nokta farkı önemsiz) düzeltilmiş soru olduğu gibi kullanılır
    monkeypatch.setattr(rag, "complete", lambda *_a, **_k: "AGNO'm 2,45; İME'ye başvurabilir miyim?")
    assert rag.rewrite_question("agnom 2.45 basvurabilirmiyim", []) == "AGNO'm 2,45; İME'ye başvurabilir miyim?"


def test_strip_citations_keeps_explanations():
    sources = ["2026-2027 Bahar İME Takvimi", "İME Uygulama Yönergesi, Madde 11(a)"]
    answer = (
        "Başvuru 15 Ocak 2027'ye kadar yapılır (2026-2027 Bahar İME Takvimi).\n"
        "Devamsızlık sınırı %20'dir (İME Uygulama Yönergesi, Madde 11(a); İME Takvimi).\n"
        "Bölüme başvurun (ör. bölüm sekreterliği).\n"
        "(İME Sıkça Sorulan Sorular)"
    )
    assert rag.strip_citations(answer, sources) == (
        "Başvuru 15 Ocak 2027'ye kadar yapılır.\n"
        "Devamsızlık sınırı %20'dir.\n"
        "Bölüme başvurun (ör. bölüm sekreterliği)."
    )


def test_present_answer_strips_citations_but_keeps_sources():
    result = {
        "answer": "Maaş zorunlu değildir. (İME Sıkça Sorulan Sorular)",
        "sources": ["İME Sıkça Sorulan Sorular"], "templates": [], "faq_id": 3,
    }
    shown = rag.present_answer(result)
    assert shown["answer"] == "Maaş zorunlu değildir."
    assert shown["sources"] == ["İME Sıkça Sorulan Sorular"] and "faq_id" not in shown
