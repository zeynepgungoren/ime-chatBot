"""SSS yardımcılarının testleri (dil modeli ve veritabanı gerektirmez)."""

from types import SimpleNamespace

import pytest

from app.services.faq_service import (
    CATEGORIES,
    categorize,
    is_publishable,
    is_stale,
    knowledge_fingerprint,
    mask_personal_data,
    normalize_question,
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


def test_categorize_by_topic():
    # Gerçek SSS sorularından; kategori kaynağa değil sorunun konusuna göre
    cases = {
        "İME nedir?": "Diğer",
        "İME'ye başvurmak için AGNO kaç olmalı?": "Başvuru ve Kontenjan",
        "Endüstri Mühendisliği için İME kontenjanı kaçtır?": "Başvuru ve Kontenjan",
        "Kimler İME'ye başvurabilir?": "Başvuru ve Kontenjan",
        "Başvuru formunu en geç ne zaman teslim etmeliyim?": "Takvim ve Tarihler",
        "İME hangi dönemde yapılır?": "Takvim ve Tarihler",
        "Poster sunumu tarihleri ne zaman?": "Takvim ve Tarihler",
        "İME'de en fazla kaç gün devamsızlık yapabilirim?": "Diğer",
        "İki gün raporlu, dört gün raporsuz işe gitmezsem ne olur?": "Diğer",
        "İME öğrencisinin sigortasını kim öder?": "Diğer",
        "İME öğrencisinin maaşını okul mu ödüyor?": "Diğer",
        "Final raporu şablonu nerede?": "Belgeler ve Formlar",
        "İME yönergesine nereden ulaşabilirim?": "Belgeler ve Formlar",
        "İME Uygulama Yönergesi neyi düzenler?": "Diğer",
        "İME takviminin PDF bağlantısı nedir?": "Takvim ve Tarihler",
        "Fakültenin anlaşmalı olduğu kuruluşlar hangileri?": "Diğer",
        "İME'de başarısız olursam ne olur?": "Rapor, Sunum ve Değerlendirme",
        "Bitirme projesine bahar yarıyılında devam edip İME posterini sunabilir miyim?":
            "Rapor, Sunum ve Değerlendirme",
        "İME için işletmeyi kim buluyor?": "Diğer",
        "Anlaşmalı şirketler hangileri?": "Diğer",
        "İşletme beni takip etmek zorunda mı?": "Diğer",
    }
    for question, category in cases.items():
        assert categorize(question) == category, question
    assert all(c in CATEGORIES for c in cases.values())
    assert categorize("Notunu nasıl öğrenirim?") == "Rapor, Sunum ve Değerlendirme"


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

    def commit(self):
        pass


def test_refresh_keeps_manual_answers(monkeypatch):
    import app.services.faq_service as faq

    manual = SimpleNamespace(
        is_manual=True, answer="Yönetici cevabı", source_document_ids=[1],
        question="Soru A", question_embedding=[0.1], kb_fingerprint=None, updated_at=None,
    )
    bot = SimpleNamespace(
        is_manual=False, answer="Eski bot cevabı", source_document_ids=[1],
        question="Soru B", question_embedding=[0.2], kb_fingerprint="fp", updated_at=None,
    )
    db = _FakeDb([manual, bot])
    asked = []
    monkeypatch.setattr(faq, "current_state", lambda _db: ({2}, set(), "fp"))  # belge 1 pasif
    monkeypatch.setattr(faq, "answer_question", lambda _db, q, _v: asked.append(q) or {
        "answer": "Kaynak yok", "sources": [], "templates": [], "source_document_ids": [],
    })
    stats = {"refreshed": 0, "removed": 0, "needs_review": 0}

    faq._refresh_stale_items(db, stats)

    # Yönetici cevabı ne yeniden üretilir ne silinir; yalnızca sayılır
    assert manual.answer == "Yönetici cevabı" and manual not in db.deleted
    assert asked == ["Soru B"]
    assert db.deleted == [bot]
    assert stats == {"refreshed": 0, "removed": 1, "deferred": 0, "needs_review": 1}


def test_suggest_faq_filters_hidden_stale_and_far_items(monkeypatch):
    import app.services.faq_service as faq

    def item(i, stale=False, manual=False):
        return SimpleNamespace(
            id=i, category="Takvim", question=f"Soru {i}", answer="Cevap", reference_article=None,
            ask_count=1, last_asked_at=None, updated_at=None, is_manual=manual,
            source_document_ids=[99] if stale else [1], kb_fingerprint="fp",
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
    monkeypatch.setattr(faq, "current_state", lambda _db: ({1}, set(), "fp"))

    assert [s["id"] for s in faq.suggest_faq(db, [0.0])] == [1, 3]
    rows[:] = []
    assert faq.suggest_faq(db, [0.0]) == []


def test_is_stale_accepts_current_document_links():
    item = SimpleNamespace(source_document_ids=[], answer="Yönerge: https://x/yonerge-v2.pdf")
    assert not is_stale(item, {6}, {"https://x/yonerge-v2.pdf"})
    assert is_stale(item, {6}, {"https://x/yonerge-v1.pdf"})  # yönerge değişti


def test_knowledge_fingerprint_changes_with_documents_and_templates():
    tpl = [("Staj Raporu", "https://x/rapor.docx", "docx")]
    base = knowledge_fingerprint({6, 7}, tpl)
    assert knowledge_fingerprint({7, 6}, list(tpl)) == base  # sıra önemsiz
    assert knowledge_fingerprint({6, 8}, tpl) != base  # yeni takvim sürümü
    assert knowledge_fingerprint({6, 7}, tpl + [("Poster", "https://x/poster.pptx", "pptx")]) != base
    assert knowledge_fingerprint({6, 7}, []) != base  # şablon kaldırıldı


def test_is_stale_when_knowledge_base_changed_for_bot_answers_only():
    bot = SimpleNamespace(is_manual=False, source_document_ids=[6], answer="Cevap", kb_fingerprint="eski")
    manual = SimpleNamespace(is_manual=True, source_document_ids=[6], answer="Cevap", kb_fingerprint=None)
    assert is_stale(bot, {6}, set(), "yeni")
    assert not is_stale(bot, {6}, set(), "eski")
    assert is_stale(SimpleNamespace(**{**vars(bot), "kb_fingerprint": None}), {6}, set(), "yeni")
    assert not is_stale(manual, {6}, set(), "yeni")  # yönetici cevabı özetten etkilenmez


def test_refresh_respects_budget_oldest_first(monkeypatch):
    import app.services.faq_service as faq
    from datetime import datetime

    items = [
        SimpleNamespace(
            is_manual=False, answer="Eski", source_document_ids=[1], question=f"Soru {i}",
            question_embedding=[0.1], kb_fingerprint="eski", updated_at=datetime(2026, 12, 1 + i),
            reference_article=None, category=None,
        )
        for i in range(5)
    ]
    db = _FakeDb(list(reversed(items)))
    asked = []
    monkeypatch.setattr(faq, "MAX_REFRESH_PER_RUN", 2)
    monkeypatch.setattr(faq, "current_state", lambda _db: ({1}, set(), "yeni"))
    monkeypatch.setattr(faq, "is_publishable", lambda *a: True)
    monkeypatch.setattr(faq, "answer_question", lambda _db, q, _v: asked.append(q) or {
        "answer": "Yeni cevap", "sources": ["Yönerge"], "templates": [], "source_document_ids": [1],
    })
    stats = {"refreshed": 0, "removed": 0, "needs_review": 0}

    faq._refresh_stale_items(db, stats)

    assert asked == ["Soru 0", "Soru 1"]  # en eski iki cevap
    assert items[0].kb_fingerprint == "yeni" and items[0].answer == "Yeni cevap"
    assert items[4].kb_fingerprint == "eski"  # sonraki geceye kaldı
    assert stats["deferred"] == 3 and stats["refreshed"] == 2


def test_mask_personal_data_keeps_links():
    # Belge adresindeki uzun sayı kişisel veri değildir; gizlenirse bağlantı bozulur
    text = "PDF: https://x.edu.tr/uploads/1765445344295.pdf ve öğrenci no 201813709012"
    assert mask_personal_data(text) == "PDF: https://x.edu.tr/uploads/1765445344295.pdf ve öğrenci no [gizlendi]"


class _CountQuery:
    def __init__(self, n):
        self.n = n

    def filter(self, *a):
        return self

    def count(self):
        return self.n


class _DeleteSession:
    def __init__(self, remaining):
        self.remaining, self.deleted = remaining, []

    def delete(self, obj):
        self.deleted.append(obj)

    def flush(self):
        pass

    def query(self, *a):
        return _CountQuery(self.remaining)


def test_delete_question_log_removes_title_made_from_it():
    from types import SimpleNamespace

    from app.services.faq_service import delete_question_log

    def make(question="ben ahmet kontenjan kaç", manual=False):
        item = SimpleNamespace(id=7, question=question, is_manual=manual, ask_count=3)
        return SimpleNamespace(id=1, question="ben ahmet kontenjan kaç", faq_item=item), item

    # Başlık bu kaydın metniyle açılmış ve başka soru yok: kişisel veri taşıyabilir, silinir
    log, item = make()
    db = _DeleteSession(remaining=0)
    assert delete_question_log(db, log) is None and db.deleted == [log, item]

    # Temiz başlık, başka sorular bağlı: kalır, sayı güncellenir
    log, item = make(question="Bilgisayar Mühendisliği için İME kontenjanı kaç kişidir?")
    db = _DeleteSession(remaining=2)
    assert delete_question_log(db, log) is item and item.ask_count == 2 and db.deleted == [log]

    # Yönetici cevabı olan başlık korunur
    log, item = make(manual=True)
    db = _DeleteSession(remaining=0)
    assert delete_question_log(db, log) is item and item.ask_count == 1


def test_set_question_recategorizes(monkeypatch):
    from types import SimpleNamespace

    import app.services.faq_service as fs

    monkeypatch.setattr(fs, "embed_query", lambda q: [0.5])
    item = SimpleNamespace(question="x", question_embedding=None, category="Diğer", updated_at=None)
    fs.set_question(item, "İME sigortasını kim öder?")
    assert (item.question, item.question_embedding, item.category) == (
        "İME sigortasını kim öder?", [0.5], "Diğer")


def test_cluster_new_logs_skips_log_deleted_during_run():
    """Gece görevi sürerken silinen kayıt (StaleDataError) yalnızca atlanır."""
    from sqlalchemy.orm.exc import StaleDataError

    import app.services.faq_service as faq

    logs = [SimpleNamespace(id=i, is_answered=False, clustered_at=None) for i in (1, 2, 3)]
    events = []

    class Savepoint:
        def commit(self):
            events.append("commit")

        def rollback(self):
            events.append("rollback")

    class Query:
        def filter(self, *a):
            return self

        def order_by(self, *a):
            return self

        def all(self):
            return logs

    class DB:
        def query(self, *a):
            return Query()

        def begin_nested(self):  # SQLAlchemy kayıt noktası (SAVEPOINT)
            return Savepoint()

        def commit(self):
            events.append("db-commit")

        def flush(self):
            # 2. kayıt bu arada silinmiş
            if logs[1].clustered_at and "stale" not in events:
                events.append("stale")
                raise StaleDataError("0 were matched")

    stats = {"processed_logs": 0}
    faq._cluster_new_logs(DB(), stats)
    assert stats["processed_logs"] == 2
    # İşlenen her kayıt hemen kalıcı olarak kaydedilir
    assert events == ["commit", "db-commit", "stale", "rollback", "commit", "db-commit"]

@pytest.mark.parametrize("number", [
    "201813709012", "no201813709012", "2018 1370 9012", "201-813-709-012", "123 456 789 01",
    "05321234567", "0532.123.45.67", "+90 532 123 45 67", "(0532) 123 45 67",
    "TR12 0001 0002 0003 0004 0005 06", "TR120001000200030004000506", "ayse.y@ogr.balikesir.edu.tr",
])
def test_mask_personal_data_formats(number):
    masked = mask_personal_data(f"Bilgim {number} onaylandı mı?")
    assert "[gizlendi]" in masked
    assert not any(c.isdigit() for c in masked) and "@" not in masked


@pytest.mark.parametrize("text", [
    "2026-2027 2027-2028 yılları", "15.01.2027 22.01.2027 arası", "15 01 2027 ile 22 01 2027",
    "2027-01-15 2027-01-22 arası", "15/01/2027 - 22/01/2027", "AGNO 2.45, 3 gün raporlu 4 gün izinli",
    "Bölüm telefonu 0266 612 11 94", "Madde 11 (2) 40 15 30 kişi", "08:00-17:00 arası 240 AKTS",
])
def test_mask_personal_data_keeps_ordinary_numbers(text):
    assert mask_personal_data(text) == text
