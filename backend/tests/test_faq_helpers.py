"""SSS yardımcılarının testleri (dil modeli ve veritabanı gerektirmez)."""

from types import SimpleNamespace

from app.services.faq_service import (
    normalize_question,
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


def test_categorize_by_question_content():
    """Konu, cevabın kaynağına göre değil sorunun içeriğine göre belirlenir."""
    cases = {
        "kontenjan": "Başvuru ve Kontenjan",
        "Endüstri mühendisliği için kontenjan kaç?": "Başvuru ve Kontenjan",
        "Ortalama kaç olmalı?": "Başvuru ve Kontenjan",
        "kimler imeye başvurabilri": "Başvuru ve Kontenjan",
        "ime tarihler,": "Takvim ve Tarihler",
        "İME hangi dönemde yapılır?": "Takvim ve Tarihler",
        "anlaşmalı olunan şirketşer": "İşletme",
        "İME için işletmeyi kim buluyor?": "İşletme",
        "2 gün raporlu 4 gğn raporsun işe gitmedim": "Devamsızlık",
        "İME'de en fazla kaç gün devamsızlık yapabilirim?": "Devamsızlık",
        "Final raporu şablonu nerede?": "Raporlar ve Belgeler",
        "imde başarsız olursam ne olur": "Diğer",
        "sigortayı kim ödüyor": "Diğer",
        "ime nedir": "Diğer"  # cevapta "işletme" geçse de,
    }
    for question, topic in cases.items():
        assert categorize(question) == topic, question
    # Soruda ipucu yoksa cevaba bakılır; orada da yoksa "Diğer"
    assert categorize("bunu nereden bulurum", "Bölüm kontenjanı 40 kişidir.") == "Başvuru ve Kontenjan"
    assert categorize("merhaba", "") == "Diğer"


def test_normalize_question():
    assert normalize_question("İME'ye  başvuru?") == normalize_question("ime ye başvuru")


def test_is_stale():
    item = SimpleNamespace(source_document_ids=[4], answer="… (2026-2027 Bahar İME Takvimi)")
    assert not is_stale(item, active_doc_ids={4, 6}, template_paths=set())
    assert is_stale(item, active_doc_ids={5, 6}, template_paths=set())  # takvim değişti

    tpl_item = SimpleNamespace(source_document_ids=None, answer="İndirin: https://x/rapor.docx.")
    assert not is_stale(tpl_item, set(), {"https://x/rapor.docx"})
    assert is_stale(tpl_item, set(), {"https://x/yeni-rapor.docx"})  # bağlantı kalktı


class _FakeDb:
    """_refresh_stale_items için yeterli kadar Session taklidi."""

    def __init__(self, items):
        self.items = items
        self.deleted = []

    def query(self, _model):
        return SimpleNamespace(all=lambda: list(self.items))

    def delete(self, item):
        self.deleted.append(item)

    def flush(self):
        pass


def test_refresh_keeps_manual_answers(monkeypatch):
    import app.services.faq_service as faq

    manual = SimpleNamespace(
        is_manual=True, answer="Yönetici cevabı", source_document_ids=[1],
        question="Soru A", question_embedding=[0.1],
    )
    bot = SimpleNamespace(
        is_manual=False, answer="Eski bot cevabı", source_document_ids=[1],
        question="Soru B", question_embedding=[0.2],
    )
    db = _FakeDb([manual, bot])
    asked = []
    monkeypatch.setattr(faq, "current_state", lambda _db: ({2}, set()))  # belge 1 pasif
    monkeypatch.setattr(faq, "answer_question", lambda _db, q, _v: asked.append(q) or {
        "answer": "Kaynak yok", "sources": [], "templates": [], "source_document_ids": [],
    })
    stats = {"refreshed": 0, "removed": 0, "needs_review": 0}

    faq._refresh_stale_items(db, stats)

    # Yönetici cevabı ne yeniden üretilir ne silinir; yalnızca sayılır
    assert manual.answer == "Yönetici cevabı" and manual not in db.deleted
    assert asked == ["Soru B"]
    assert db.deleted == [bot]
    assert stats == {"refreshed": 0, "removed": 1, "needs_review": 1}


def test_suggest_faq_filters_hidden_stale_and_far_items(monkeypatch):
    import app.services.faq_service as faq

    def item(i, stale=False, manual=False):
        return SimpleNamespace(
            id=i, category="Takvim", question=f"Soru {i}", answer="Cevap", reference_article=None,
            ask_count=1, last_asked_at=None, updated_at=None, is_manual=manual,
            source_document_ids=[99] if stale else [1],
        )

    # (başlık, kosinüs uzaklığı); veritabanı en yakından uzağa sıralı döndürür
    rows = [
        (item(1), 0.10),                          # 0.90
        (item(2, stale=True), 0.11),              # bayat bot cevabı: gösterilmez
        (item(3, stale=True, manual=True), 0.13), # 0.87, bayat ama yönetici cevabı: gösterilir
        (item(4), 0.17),                          # 0.83: en iyiden 0.07 geride, kesilir
        (item(5), 0.18),
    ]

    class Query:
        def filter(self, *a):
            return self

        def order_by(self, *a):
            return self

        def limit(self, *a):
            return self

        def all(self):
            return rows

    db = SimpleNamespace(query=lambda *a: Query())
    monkeypatch.setattr(faq, "current_state", lambda _db: ({1}, set()))

    assert [s["id"] for s in faq.suggest_faq(db, [0.0])] == [1, 3]
    rows[:] = []
    assert faq.suggest_faq(db, [0.0]) == []


def test_is_stale_accepts_current_document_links():
    item = SimpleNamespace(source_document_ids=[], answer="Yönerge: https://x/yonerge-v2.pdf")
    assert not is_stale(item, {6}, {"https://x/yonerge-v2.pdf"})
    assert is_stale(item, {6}, {"https://x/yonerge-v1.pdf"})  # yönerge değişti


def test_mask_personal_data_keeps_links():
    # Belge adresindeki uzun sayı kişisel veri değildir; gizlenirse bağlantı bozulur
    text = "PDF: https://x.edu.tr/uploads/1765445344295.pdf ve öğrenci no 201813709012"
    assert mask_personal_data(text) == "PDF: https://x.edu.tr/uploads/1765445344295.pdf ve öğrenci no [gizlendi]"


def test_new_faq_item_uses_question_and_answer_as_asked(monkeypatch):
    """Yeni başlık öğrencinin sorusuyla ve botun verdiği cevapla açılır; dil modeli çağrılmaz."""
    import app.services.faq_service as faq

    log = SimpleNamespace(question="kontenjan kaç", answer="40 kişi. (2026-2027 Bahar İME Takvimi)",
                          question_embedding=[0.1], created_at=None)
    given = {"answer": log.answer, "sources": ["2026-2027 Bahar İME Takvimi"], "templates": [],
             "source_document_ids": [5]}
    regenerated = []
    monkeypatch.setattr(faq, "answer_question", lambda *a: regenerated.append(a) or given)
    db = SimpleNamespace(add=lambda _i: None, flush=lambda: None)
    stats = {"new_items": 0}

    monkeypatch.setattr(faq, "_answer_from_log", lambda _db, _log: (given, False))
    item = faq._create_faq_item(db, log, stats)
    assert item.question == "kontenjan kaç"  # yeniden yazılmadı
    assert item.answer == log.answer and item.source_document_ids == [5]
    assert item.category == "Başvuru ve Kontenjan" and regenerated == []  # konu sorudan

    # Takvim soru sorulduktan sonra değiştiyse cevap güncel belgeyle yeniden üretilir
    monkeypatch.setattr(faq, "_answer_from_log", lambda _db, _log: (given, True))
    faq._create_faq_item(db, log, stats)
    assert len(regenerated) == 1 and stats["new_items"] == 2


def test_source_doc_types():
    from app.services.faq_service import _source_doc_types

    assert _source_doc_types(["İME Uygulama Yönergesi, Madde 9", "2026-2027 Bahar İME Takvimi"]) == {"yonerge", "takvim"}
    assert _source_doc_types([]) == set()


class _FakeSession:
    def __init__(self, log):
        self.log, self.commits, self.rollbacks = log, 0, 0

    def get(self, _model, _id):
        return self.log

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


def test_add_to_faq_links_question_immediately(monkeypatch):
    import app.services.faq_service as faq

    log = SimpleNamespace(clustered_at=None, faq_id=None)
    db = _FakeSession(log)
    recounted = []
    monkeypatch.setattr(faq, "SessionLocal", lambda: db)
    monkeypatch.setattr(faq, "_cluster_log", lambda _db, lg, _s: setattr(lg, "faq_id", 7))
    monkeypatch.setattr(faq, "_recount", lambda _db, only_faq_id=None: recounted.append(only_faq_id))

    faq.add_to_faq(1)
    assert log.faq_id == 7 and recounted == [7] and db.commits == 1


def test_add_to_faq_leaves_question_for_nightly_on_error(monkeypatch):
    """Groq kotası doluysa soru işlenmemiş kalır (gece görevi yeniden dener), hata yayılmaz."""
    import app.services.faq_service as faq

    log = SimpleNamespace(clustered_at=None, faq_id=None)
    db = _FakeSession(log)
    monkeypatch.setattr(faq, "SessionLocal", lambda: db)

    def quota_full(*_a):
        raise RuntimeError("rate limit")

    monkeypatch.setattr(faq, "_cluster_log", quota_full)
    faq.add_to_faq(1)  # istisna fırlatmaz
    assert db.rollbacks == 1 and db.commits == 0 and log.clustered_at is None
