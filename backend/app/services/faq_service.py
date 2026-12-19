"""Soru kaydı ve 'Sıkça Sorulan Sorular' (SSS) listesi.

İki katman:
1. question_logs: Sorulan her soru ve cevabı /chat sırasında olduğu gibi kaydedilir
   (kişisel veriler gizlenerek). Gizlidir ve silinmez; analiz için kullanılabilir.
2. faq_items: Herkese açık SSS. Gece çalışan görev (rebuild_faq) kayıtlardan üretir:
   - Aynı anlamdaki soruları tek başlıkta toplar (embedding aday bulur, dil modeli
     karar verir). Yalnızca embedding yetmez: "Bilgisayar Müh. kontenjanı kaç?" ile
     "Makine Müh. kontenjanı kaç?" 0.91 benzerlik verirken aynı anlamdaki
     "AGNO şartı nedir?" / "Not ortalamam en az kaç olmalı?" 0.65 verir.
   - Her başlık için dil modeline temiz, genel bir soru yazdırır (isim, numara,
     selamlaşma listeye girmez) ve cevabı bu sorudan güncel belgelerle üretir.
   - Dayandığı belge pasife çekilmiş (ör. yeni takvim gelmiş) başlıkların cevabını
     yeniden üretir; artık cevaplanamıyorsa başlığı kaldırır.
   Liste, yeniden üretim beklenirken bile bayat cevap göstermez (list_faq filtresi).

Kullanıcıya ait hiçbir bilgi (IP, kimlik, oturum) saklanmaz.
"""

import hashlib
import logging
import re
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.database import SessionLocal
from app.core.text import tr_lower
from app.models.document import Document, FaqItem, QuestionLog, Template
from app.services.llm import complete, embed_query
from app.services.question_matching import find_same_questions
from app.services.rag_service import (
    DUYURULAR_URL,
    active_document_links,
    answer_question,
    find_matching_templates,
    find_requested_documents,
    linked_web_items,
)

logger = logging.getLogger(__name__)

# Bu benzerliğin altındaki sorular kesin farklı kabul edilir. Ölçümde aynı anlamlı
# sorular 0.65'e kadar düştü, bu yüzden eşik geniş tutulur; kesin kararı dil modeli verir.
DUPLICATE_CANDIDATE_SIMILARITY = 0.60
MAX_DUPLICATE_CANDIDATES = 5
SOURCE_SEPARATOR = "; "

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Gizlenmek için bozulmuş adresler: "ali [at] x.com", "ali(at)x(nokta)com", "ali at x.com"
_OBFUSCATED_EMAIL_RE = re.compile(
    r"[\w.+-]+(?:\s*[\[({]\s*(?:at|et|@)\s*[\])}]\s*|\s+@\s*|@\s+|\s+at\s+)"
    r"[\w-]+(?:(?:\.|\s*[\[({]\s*(?:dot|nokta|\.)\s*[\])}]\s*|\s+(?:dot|nokta)\s+)[\w-]+)+",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?90[\s.-]?)?\(?0?5\d{2}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}(?!\d)"
)
_IBAN_RE = re.compile(r"(?<!\w)TR\d{2}(?:\s?\d{4}){5}\s?\d{2}(?!\d)", re.IGNORECASE)
_LONG_NUMBER_RE = re.compile(r"(?<!\d)\d{7,}(?!\d)")  # öğrenci no, TC kimlik no vb.
# Boşluk/tire ile ayrılmış numara: "2018 1370 9012", "123 456 789 01"
_GROUPED_NUMBER_RE = re.compile(r"(?<!\d)(?<!\d[.,/])\d{2,4}(?:[ -]\d{2,4}){2,}(?!\d)(?![.,/]\d)")
MIN_GROUPED_DIGITS = 9
# Numara sanılmaması gerekenler: yıllar ve tarihler ("2026-2027", "2027-01-15 2027-01-22",
# "15 01 2027") ile kurumların sabit telefonları ("0266 612 11 94")
_YEARS_OR_DATES_RE = re.compile(
    r"(?:(?:(?:19|20)\d{2}(?:[ -]\d{2}[ -]\d{2})?|\d{2}[ -]\d{2}[ -](?:19|20)\d{2})(?:[ -]|$))+"
)
_LANDLINE_RE = re.compile(r"0[234]\d{2}[ -]\d{3}[ -]\d{2}[ -]\d{2}")
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+")

CANONICAL_QUESTION_PROMPT = """Bir öğrencinin İME (İşletmede Mesleki Eğitim) hakkındaki sorusunu,
herkese açık "Sıkça Sorulan Sorular" listesinde gösterilecek bir soruya dönüştür.
- Anlamı ve kapsamı aynen koru: bölüm adı, öğretim türü, tarih, belge adı gibi
  ayrıntıları çıkarma, yenisini ekleme.
- İsim, öğrenci numarası, iletişim bilgisi, selamlaşma, "hocam" gibi hitaplar ve
  kişisel hikâyeyi çıkar.
- Kısa, düzgün imlalı, resmi Türkçe tek bir soru cümlesi yaz; "İME" kısaltmasını
  açılımını (parantez içinde vb.) yazmadan kullan.
- Sana botun bu soruya verdiği CEVAP da verilebilir: sorunun konusunu ondan anla ama
  konuyu asla değiştirme. Soru tek kelime veya eksikse ("sigorta", "kontenjan",
  "takvim bağlantısı") cevabın verdiği bilgiyi soran bir soru yaz
  (örn. "kontenjan" + Bilgisayar Mühendisliği kontenjanını veren cevap ->
  "Bilgisayar Mühendisliği için İME kontenjanı kaç kişidir?").
Yalnızca soruyu yaz, başka hiçbir şey yazma."""


# ----------------------------------------------------------------- yardımcılar


def _mask_grouped_number(match: re.Match) -> str:
    text = match.group()
    if (
        sum(c.isdigit() for c in text) < MIN_GROUPED_DIGITS
        or _YEARS_OR_DATES_RE.fullmatch(text)
        or _LANDLINE_RE.fullmatch(text)
    ):
        return text
    return "[gizlendi]"


def _mask_plain(text: str) -> str:
    text = _EMAIL_RE.sub("[gizlendi]", text)
    text = _OBFUSCATED_EMAIL_RE.sub("[gizlendi]", text)
    text = _IBAN_RE.sub("[gizlendi]", text)
    text = _PHONE_RE.sub("[gizlendi]", text)
    text = _GROUPED_NUMBER_RE.sub(_mask_grouped_number, text)
    return _LONG_NUMBER_RE.sub("[gizlendi]", text)


def mask_personal_data(text: str) -> str:
    """E-posta, cep telefonu, IBAN ve uzun numaraları (öğrenci/TC no) gizler. Soru
    dil modeline (Groq) gönderilmeden ve veritabanına yazılmadan önce uygulanır.
    İsimleri tanımaz.

    Bağlantılara dokunulmaz: belge adreslerindeki uzun sayılar
    (".../uploads/1765445344295.pdf") kişisel veri değildir; gizlenirse bağlantı bozulur.
    """
    parts, last = [], 0
    for url in _URL_RE.finditer(text):
        parts += [_mask_plain(text[last : url.start()]), url.group()]
        last = url.end()
    parts.append(_mask_plain(text[last:]))
    return "".join(parts)


def normalize_question(text: str) -> str:
    return " ".join(re.findall(r"\w+", tr_lower(text)))


def is_publishable(answer: str, sources: list[str], templates: list[dict]) -> bool:
    """Yalnızca resmi bir kaynağa dayanan cevaplar SSS'ye girer.

    Bot "hüküm bulunmamaktadır" dediğinde kaynak boş döner; bu sorular
    (kapsam dışı, kişisel veya anlamsız sorular dahil) listelenmez.
    """
    if sources:
        return True
    return any(str(t["file_path"]) in answer for t in templates)


# SSS konuları, öğrencinin İME sürecindeki sırasıyla (arayüz bu sırayla gösterir).
# Kategori, cevabın kaynağına (yönerge, takvim, duyuru) göre değil sorunun konusuna
# göre belirlenir: öğrenci "takvim belgesi"ni değil "başvuru tarihini" arar.
CATEGORY_OTHER = "Diğer"
# SSS'deki başlıklar, gösterim sırasıyla (arayüzdeki app.js CATEGORIES ile aynı)
CATEGORIES = [
    "Takvim ve Tarihler",
    "Başvuru ve Kontenjan",
    "Rapor, Sunum ve Değerlendirme",
    "Belgeler ve Formlar",
    CATEGORY_OTHER,
]

# Sıra önemlidir: ilk eşleşen kural kazanır. Kelimeler kelime başında aranır
# ("rapor" -> "raporu", "raporlar"). Tarih soran her soru (başvuru, poster sunumu
# dahil) önce "Takvim ve Tarihler"e girer. Devamsızlık, sigorta/ücret ve işletme
# soruları ayrı başlık değildir ("Diğer"); kuralları yine de baştadır, yoksa
# "raporlu" devamsızlık sorusu "Rapor"a, "devamsızlık yapabilir miyim" "Başvuru"ya düşer.
CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Takvim ve Tarihler", ("ne zaman", "tarih", "takvim", "son gün", "en geç", "hangi dönem",
                            "hangi yarıyıl", "hangi ay", "başlıyor", "başlar", "bitiyor", "biter")),
    (CATEGORY_OTHER, ("devamsız", "devam zorunlu", "izin", "raporlu", "raporsuz", "sağlık raporu",
                      "doktor raporu", "mazeret", "hastalan", "gitmedim", "gidemedim", "gitmezsem")),
    (CATEGORY_OTHER, ("sigorta", "sgk", "maaş", "ücret", "ödeme", "ödüyor", "ödenir", "para",
                      "iş kazası")),
    ("Belgeler ve Formlar", ("şablon", "form", "dilekçe", "indir", "belge", "doküman", "bağlantı",
                             "link", "pdf", "nereden ulaş", "nereden bul")),
    ("Rapor, Sunum ve Değerlendirme", ("rapor", "poster", "sunum", "değerlendir", "not", "başarı",
                                       "başarısız", "geçme", "puan", "bitirme projesi", "defter")),
    (CATEGORY_OTHER, ("işletme", "firma", "şirket", "anlaşmalı", "kuruluş", "kurum", "iş yeri",
                      "işyeri", "mentor", "mentör", "yurt dışı", "yurtdışı")),
    ("Başvuru ve Kontenjan", ("başvur", "şart", "koşul", "agno", "ortalama", "kontenjan", "kimler",
                              "katılabil", "yapabil", "disiplin", "kaç kişi", "kaç öğrenci", "seçil")),
]


def categorize(question: str) -> str:
    """Sorunun konusuna göre SSS kategorisi; eşleşme yoksa "Diğer"."""
    text = tr_lower(question)
    for category, keywords in CATEGORY_RULES:
        if any(re.search(rf"(?<!\w){re.escape(k)}", text) for k in keywords):
            return category
    return CATEGORY_OTHER


def canonicalize_question(question: str, answer: str | None = None) -> str:
    """SSS'de gösterilecek temiz, genel soru metnini üretir.

    answer: botun bu soruya verdiği cevap. Kısa sorularda ("sigorta") model cevap
    görmeden konuyu tahmin edip değiştirebiliyor; cevap konuyu sabitler.
    """
    content = f"SORU: {question}\n\nCEVAP: {answer}" if answer else question
    canonical = complete(CANONICAL_QUESTION_PROMPT, content).strip('"“”')
    # Model kişisel veriyi kaçırırsa diye bir kez daha maskele
    return mask_personal_data(canonical) or question


# ----------------------------------------------------------- /chat: kayıt


def log_question(question: str, result: dict, query_vec: list[float]) -> None:
    """Soru-cevabı question_logs'a ekler. /chat'ten arka planda çağrılır;
    hata sohbeti etkilemez. Dil modeli çağrısı yapmaz."""
    db = SessionLocal()
    try:
        db.add(
            QuestionLog(
                question=mask_personal_data(question),
                answer=mask_personal_data(result["answer"]),
                sources=SOURCE_SEPARATOR.join(result["sources"]) or None,
                question_embedding=query_vec,
                is_answered=is_publishable(
                    result["answer"], result["sources"], result["templates"]
                ),
                # SSS'den verilen cevap: başlığı belli, gece görevi yeniden eşleştirmez
                faq_id=result.get("faq_id"),
                clustered_at=datetime.utcnow() if result.get("faq_id") else None,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Soru kaydedilemedi")
    finally:
        db.close()


# ------------------------------------------------------- gece görevi: SSS üretimi


def _apply_answer(item: FaqItem, result: dict, fingerprint: str | None) -> None:
    item.answer = result["answer"]
    item.kb_fingerprint = fingerprint
    item.reference_article = SOURCE_SEPARATOR.join(result["sources"]) or None
    item.source_document_ids = result["source_document_ids"] or None
    item.category = categorize(str(item.question))
    item.updated_at = datetime.utcnow()


def knowledge_fingerprint(active_doc_ids: set[int], templates: list[tuple[str, str, str]]) -> str:
    """Bilgi tabanının o anki hâlinin özeti: aktif belge sürümleri ve şablon listesi.

    Botun ürettiği her SSS cevabı bu özetle birlikte saklanır. Özet değişirse (bir
    belgenin yeni sürümü, yeni bir kaynak, eklenen ya da kaldırılan bir şablon) cevap
    bayat sayılır: cevap o yeni bilgiyi görmeden üretilmişti (ör. "poster şablonu
    yok" denmişti, sonra şablon siteye eklendi)."""
    parts = [f"doc:{i}" for i in sorted(active_doc_ids)]
    parts += [f"tpl:{name}|{path}|{fmt}" for name, path, fmt in sorted(templates)]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def current_state(db: Session) -> tuple[set[int], set[str], str]:
    """(aktif belge id'leri, cevaplarda geçebilecek güncel bağlantılar, bilgi tabanı özeti)"""
    active_docs = db.query(Document.id, Document.source_url).filter(Document.is_active.is_(True)).all()
    active_doc_ids = {d.id for d in active_docs}
    templates = [
        (str(t.name), str(t.file_path), str(t.file_format))
        for t in db.query(Template.name, Template.file_path, Template.file_format)
    ]
    # Cevaplardaki bağlantılar: şablonlar ve güncel yönerge/takvim PDF'leri
    template_paths = {path for _, path, _ in templates}
    template_paths |= {str(d.source_url) for d in active_docs if d.source_url}
    template_paths.add(DUYURULAR_URL)  # Eski duyuruya dayanan cevaplardaki güncellik notu
    return active_doc_ids, template_paths, knowledge_fingerprint(active_doc_ids, templates)


def is_stale(
    item: FaqItem, active_doc_ids: set[int], template_paths: set[str], fingerprint: str | None = None
) -> bool:
    """Cevap, artık aktif olmayan bir belgeye veya kaldırılmış bir şablon
    bağlantısına dayanıyorsa bayattır.

    fingerprint verilirse botun ürettiği cevap, bilgi tabanı cevap üretildikten
    sonra değiştiyse de bayattır (özeti olmayan eski cevaplar dahil). Yöneticinin
    yazdığı cevaplar bu yüzden bayat sayılmaz; her belge değişikliğinde yöneticiye
    bütün cevaplarını gözden geçirt(mek gerek)mez."""
    if fingerprint is not None and not item.is_manual and item.kb_fingerprint != fingerprint:
        return True
    if any(doc_id not in active_doc_ids for doc_id in (item.source_document_ids or [])):
        return True
    return any(url.rstrip(".,;") not in template_paths for url in _URL_RE.findall(str(item.answer)))


# Bir gecede yeniden üretilecek en fazla bayat cevap. Her cevap 1-2 dil modeli
# isteği harcar (Groq: günde 100 istek); bilgi tabanı değişince bütün bot cevapları
# bayat olur. Kalanlar sonraki gece yenilenir; o zamana kadar listede görünmez ve
# bot bu sorulara cevabı belgelerden üretir.
MAX_REFRESH_PER_RUN = 10


def _refresh_stale_items(db: Session, stats: dict) -> None:
    active_doc_ids, template_paths, fingerprint = current_state(db)
    stale_bot_items = []
    for item in db.query(FaqItem).all():
        if not is_stale(item, active_doc_ids, template_paths, fingerprint):
            continue
        if item.is_manual:
            # Yöneticinin cevabı ezilmez; yönetici ekranında "gözden geçirilmeli" görünür
            stats["needs_review"] += 1
            continue
        stale_bot_items.append(item)
    # En eski cevaplar önce
    stale_bot_items.sort(key=lambda i: i.updated_at or datetime.min)
    stats["deferred"] = max(0, len(stale_bot_items) - MAX_REFRESH_PER_RUN)
    for item in stale_bot_items[:MAX_REFRESH_PER_RUN]:
        result = answer_question(db, str(item.question), list(item.question_embedding))
        if is_publishable(result["answer"], result["sources"], result["templates"]):
            _apply_answer(item, result, fingerprint)
            stats["refreshed"] += 1
        else:
            db.delete(item)  # Güncel belgelerle artık cevaplanamıyor
            stats["removed"] += 1
        # Her cevaptan sonra kaydedilir: dil modeli kotası yarıda dolarsa yapılan
        # iş kaybolmaz, sonraki çalıştırma kaldığı yerden devam eder.
        db.commit()


def _find_matching_faq(db: Session, question: str, query_vec: list[float]) -> FaqItem | None:
    distance = FaqItem.question_embedding.cosine_distance(query_vec)
    candidates = (
        db.query(FaqItem)
        .filter(distance <= 1 - DUPLICATE_CANDIDATE_SIMILARITY)
        .order_by(distance)
        .limit(MAX_DUPLICATE_CANDIDATES)
        .all()
    )
    if not candidates:
        return None
    index = _same_question_index(question, candidates, use_llm=True)
    return None if index is None else candidates[index]


def _create_faq_item(db: Session, log: QuestionLog, stats: dict) -> FaqItem | None:
    canonical = canonicalize_question(str(log.question), str(log.answer or "") or None)
    canonical_vec = embed_query(canonical)

    # Temiz hâli zaten var olan bir başlıkla eşleşebilir
    existing = _find_matching_faq(db, canonical, canonical_vec)
    if existing is not None:
        return existing

    result = answer_question(db, canonical, canonical_vec)
    if not is_publishable(result["answer"], result["sources"], result["templates"]):
        return None

    item = FaqItem(
        question=canonical,
        question_embedding=canonical_vec,
        is_approved=False,  # Yönetici panelde onaylayınca yayımlanır
        awaiting_approval=True,
        created_at=datetime.utcnow(),
    )
    _apply_answer(item, result, current_state(db)[2])
    db.add(item)
    db.flush()
    stats["new_items"] += 1
    return item


def _cluster_new_logs(db: Session, stats: dict) -> None:
    logs = (
        db.query(QuestionLog)
        .filter(QuestionLog.clustered_at.is_(None))
        .order_by(QuestionLog.created_at)
        .all()
    )
    for log in logs:
        # Her kayıt ayrı bir kayıt noktasında işlenir ve hemen kaydedilir: görev sürerken
        # kayıt silinirse (ör. yönetici sildi) yalnızca o kayıt atlanır; dil modeli
        # kotası yarıda dolarsa işlenmiş kayıtlar kaybolmaz.
        savepoint = db.begin_nested()
        try:
            if log.is_answered:
                vec = list(log.question_embedding)
                item = _find_matching_faq(db, str(log.question), vec) or _create_faq_item(
                    db, log, stats
                )
                if item is not None:
                    log.faq_id = item.id
            log.clustered_at = datetime.utcnow()
            db.flush()
            savepoint.commit()
            db.commit()
        except StaleDataError:
            savepoint.rollback()
            logger.warning("Soru kaydı işlenirken silinmiş; atlandı")
            continue
        stats["processed_logs"] += 1


def _recount(db: Session) -> None:
    counts = dict(
        db.query(QuestionLog.faq_id, func.count(QuestionLog.id))
        .filter(QuestionLog.faq_id.isnot(None))
        .group_by(QuestionLog.faq_id)
        .all()
    )
    last_asked = dict(
        db.query(QuestionLog.faq_id, func.max(QuestionLog.created_at))
        .filter(QuestionLog.faq_id.isnot(None))
        .group_by(QuestionLog.faq_id)
        .all()
    )
    for item in db.query(FaqItem).all():
        item.ask_count = counts.get(item.id, 0) or 1
        item.last_asked_at = last_asked.get(item.id, item.last_asked_at)


def rebuild_faq() -> dict:
    """SSS'yi günceller: bayat cevapları yeniler, yeni soruları başlıklara dağıtır,
    sayıları yeniden hesaplar. Gece görevi ve elle çalıştırma için."""
    stats = {"refreshed": 0, "removed": 0, "deferred": 0, "processed_logs": 0, "new_items": 0,
             "needs_review": 0}
    db = SessionLocal()
    try:
        _refresh_stale_items(db, stats)
        _cluster_new_logs(db, stats)
        _recount(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return stats


# ------------------------------------------------------- yönetici: elle cevap


def current_versions_of(db: Session, doc_ids: list[int]) -> list[int]:
    """Verilen belgelerin türlerindeki (yönerge, takvim) güncel aktif belgeler.

    Yönetici cevabı kaydettiğinde cevabın "hangi belge sürümüne göre doğrulandığı"
    bu listeyle tutulur; o belgeler de değişince başlık yeniden gözden geçirilmeli olur.
    """
    if not doc_ids:
        return []
    doc_types = {t for (t,) in db.query(Document.doc_type).filter(Document.id.in_(doc_ids))}
    if not doc_types:
        return []
    return sorted(
        d.id
        for d in db.query(Document.id).filter(
            Document.doc_type.in_(doc_types), Document.is_active.is_(True)
        )
    )


def set_manual_answer(db: Session, item: FaqItem, answer: str) -> None:
    """Yöneticinin yazdığı cevabı kaydeder. Gece görevi bu cevaba dokunmaz."""
    item.answer = answer
    item.is_manual = True
    item.edited_at = datetime.utcnow()
    item.updated_at = item.edited_at
    item.source_document_ids = current_versions_of(db, list(item.source_document_ids or [])) or None


def set_question(item: FaqItem, question: str) -> None:
    """SSS'de görünen soru metnini değiştirir. Benzer soruların bu başlığa
    bağlanması ve kategori yeni metne göre yapılır."""
    item.question = question
    item.question_embedding = embed_query(question)
    item.category = categorize(question)
    item.updated_at = datetime.utcnow()


def delete_question_log(db: Session, log: QuestionLog) -> FaqItem | None:
    """Soru kaydını kalıcı olarak siler (ör. isim gibi gizlenemeyen kişisel veri).

    Kaydın başlığı, başka soru bağlı değilse ve metni bu kaydın kendisiyse
    (soru olduğu gibi başlık yapılmışsa) aynı kişisel veriyi taşıyabileceği için
    o da silinir; yönetici cevabı olan başlıklar korunur. Kalan başlığı döndürür.
    """
    item = log.faq_item
    db.delete(log)
    db.flush()
    if item is None:
        return None
    remaining = db.query(QuestionLog).filter(QuestionLog.faq_id == item.id).count()
    if remaining == 0 and not item.is_manual and item.question == log.question:
        db.delete(item)
        db.flush()
        return None
    item.ask_count = remaining or 1
    return item


# Yöneticinin seçtiği soru, bu kadar benzer bir başlık varsa yeni başlık açmaz
# (dil modeli çağırmadan; aynı sorunun farklı yazılışları ~0.95 üstü çıkar)
SAME_FAQ_SIMILARITY = 0.95


def faq_for_log(db: Session, log: QuestionLog) -> FaqItem:
    """Kaydın SSS başlığını döndürür; yoksa kayıttan bir başlık oluşturur.

    Yönetici henüz bir başlığa bağlanmamış bir soruyu düzenlemek veya gizlemek
    istediğinde kullanılır. Neredeyse aynı soru zaten başlıksa ona bağlanır.
    Yeni başlık botun o soruya verdiği cevapla ve öğrencinin soru metniyle açılır;
    gece görevi bu kaydı yeniden işlemez.
    """
    if log.faq_item is not None:
        return log.faq_item

    vec = list(log.question_embedding) if log.question_embedding is not None else None
    item = None
    if vec is not None:
        distance = FaqItem.question_embedding.cosine_distance(vec)
        item = (
            db.query(FaqItem)
            .filter(distance <= 1 - SAME_FAQ_SIMILARITY)
            .order_by(distance)
            .first()
        )
    if item is None:
        now = datetime.utcnow()
        item = FaqItem(
            question=log.question,
            question_embedding=vec,
            answer=log.answer,
            reference_article=log.sources,
            category=categorize(str(log.question)),
            # Cevaplanamayan sorunun bot cevabı ("hüküm yok") yayınlanmaz;
            # yönetici kendi cevabını yazınca görünür olur
            is_approved=bool(log.is_answered),
            ask_count=1,
            created_at=now,
            updated_at=now,
            last_asked_at=log.created_at,
        )
        db.add(item)
        db.flush()
    log.faq_id = item.id
    log.clustered_at = log.clustered_at or datetime.utcnow()
    db.flush()
    return item


def restore_bot_answer(db: Session, item: FaqItem) -> bool:
    """Yönetici cevabını bırakıp cevabı güncel belgelerden yeniden üretir.
    Güncel belgelerle cevap üretilemiyorsa hiçbir şeyi değiştirmez ve False döner.
    Komisyon cevapları bağlama alınmaz; aksi hâlde bot bu başlığın kendi yönetici
    cevabını kopyalardı."""
    result = answer_question(
        db, str(item.question), list(item.question_embedding), include_commission=False
    )
    if not is_publishable(result["answer"], result["sources"], result["templates"]):
        return False
    _apply_answer(item, result, current_state(db)[2])
    item.is_manual = False
    item.edited_at = None
    return True


# ---------------------------------------------------------------- /faq: liste


def list_faq(db: Session) -> list[dict]:
    """Herkese açık SSS: en çok sorulandan aza, eşitlikte en son sorulana göre.

    Dayandığı belge değişmiş (bayat) başlıklar, gece görevi cevaplarını
    yenileyene kadar gösterilmez. Yöneticinin yazdığı cevaplar bu durumda da
    görünür kalır (yönetici ekranında gözden geçirilmesi istenir).
    """
    active_doc_ids, template_paths, fingerprint = current_state(db)
    items = (
        db.query(FaqItem)
        .filter(FaqItem.is_approved.is_(True))
        .order_by(FaqItem.ask_count.desc(), FaqItem.last_asked_at.desc().nulls_last())
        .all()
    )
    return [
        _public_faq_dict(f)
        for f in items
        if _is_publicly_visible(f, active_doc_ids, template_paths, fingerprint)
    ]


def _is_publicly_visible(
    item: FaqItem, active_doc_ids: set[int], template_paths: set[str], fingerprint: str | None
) -> bool:
    return bool(item.is_manual) or not is_stale(item, active_doc_ids, template_paths, fingerprint)


def _public_faq_dict(f: FaqItem) -> dict:
    return {
        "id": f.id,
        "category": f.category,
        "question": f.question,
        "answer": f.answer,
        "sources": str(f.reference_article).split(SOURCE_SEPARATOR) if f.reference_article else [],
        "ask_count": f.ask_count,
        "last_asked_at": f.last_asked_at,
        "updated_at": f.updated_at,
        "is_manual": bool(f.is_manual),
    }


# ------------------------------------------------- /chat: SSS'deki cevabı kullanma

# Canlı soruda aday eşiği SSS derlemesindekinden (0.60) yüksektir: her aday kontrolü
# bir dil modeli isteği harcar (Groq'ta günlük istek sınırı var). Ölçüm (bge-m3, 7
# başlık): aynı sorular 0.75-0.92, farklı olup aday çıkan sorular çoğunlukla
# 0.70-0.74 ("sigorta ne zaman", "İME ne zaman başlıyor"). "Makine kontenjanı" 0.85
# verir; onu dil modeli ayırır. Eşiğin altında kalan aynı sorular yine doğru
# cevaplanır, yalnızca belgelerden üretilir.
FAQ_ANSWER_MIN_SIMILARITY = 0.75
MAX_FAQ_ANSWER_CANDIDATES = 3


def _same_question_index(question: str, candidates: list[FaqItem], use_llm: bool) -> int | None:
    """Adaylardan soruyla aynı olanın sırası. Önce yazım farkı gözetmeyen birebir
    karşılaştırma (dil modeli çağrısı yok), sonra istenirse dil modelinin kararı."""
    normalized = normalize_question(question)
    for i, c in enumerate(candidates):
        if normalize_question(str(c.question)) == normalized:
            return i
    if not use_llm:
        return None
    same = find_same_questions(question, [str(c.question) for c in candidates])
    return same[0] if same else None


def find_faq_answer(
    db: Session, question: str, query_vec: list[float], use_llm: bool = True
) -> FaqItem | None:
    """Soru, SSS'de yayımlanan bir soruyla aynıysa o başlık; değilse None.

    Yalnızca öğrenci listesinde görünen başlıklar kullanılır (onaylı ve bayat
    olmayan; yöneticinin yazdığı cevaplar her zaman). Benzerlik yalnızca aday bulur,
    aynı soru olup olmadığına dil modeli karar verir ("Bilgisayar" ile "Makine"
    kontenjanı benzer çıkar ama farklıdır). Dil modeli hata verirse None döner;
    cevap o zaman belgelerden üretilir.
    """
    distance = FaqItem.question_embedding.cosine_distance(query_vec)
    candidates = (
        db.query(FaqItem)
        .filter(
            FaqItem.is_approved.is_(True),
            FaqItem.question_embedding.isnot(None),
            distance <= 1 - FAQ_ANSWER_MIN_SIMILARITY,
        )
        .order_by(distance)
        .limit(MAX_FAQ_ANSWER_CANDIDATES)
        .all()
    )
    if not candidates:
        return None
    active_doc_ids, template_paths, fingerprint = current_state(db)
    candidates = [c for c in candidates if _is_publicly_visible(c, active_doc_ids, template_paths, fingerprint)]
    if not candidates:
        return None
    try:
        index = _same_question_index(question, candidates, use_llm)
    except Exception:
        logger.exception("SSS eşleştirmesi yapılamadı; cevap belgelerden üretilecek")
        return None
    return None if index is None else candidates[index]


def faq_chat_response(db: Session, item: FaqItem, question: str) -> dict:
    """SSS başlığının cevabını /chat cevabı biçiminde verir (generate_chat_response
    ile aynı alanlar). Şablon kartları, cevap üretilirken olduğu gibi soruya ve
    cevapta adı/adresi geçen bağlantılara göre eklenir."""
    document_links = active_document_links(db)
    templates = find_requested_documents(question, document_links) + find_matching_templates(
        db, question
    )
    all_links = [
        {"name": t.name, "file_path": t.file_path, "file_format": t.file_format}
        for t in db.query(Template)
    ] + document_links
    answer = str(item.answer)
    return {
        "answer": answer,
        "sources": str(item.reference_article).split(SOURCE_SEPARATOR) if item.reference_article else [],
        "templates": templates,
        "source_document_ids": list(item.source_document_ids or []),
        "linked_templates": linked_web_items(answer, all_links),
        "faq_id": item.id,
        "from_faq": True,
    }


# ------------------------------------------- /chat yedeği: dil modeli yokken öneri

# Ölçüm (bge-m3, gerçek SSS): aynı anlamlı sorular 0.66-0.90, ilgisiz sorular
# ("yemekhane", "merhaba", "staj defteri") en fazla 0.47 verdi.
SUGGESTION_MIN_SIMILARITY = 0.60
# Ek başlık yalnızca en iyi eşleşmeyle neredeyse berabereyse gösterilir. Ölçüm (21
# gerçek soru): ikinci sıradaki başlık hiçbir soruda doğru değildi; doğru eşleşme
# ikinciden 0.07-0.33 öndeydi ("AGNO kaç olmalı?": ortalama not 0.76, başvuru tarihi 0.69).
SUGGESTION_MAX_GAP = 0.05
MAX_SUGGESTIONS = 3


def suggest_faq(db: Session, query_vec: list[float]) -> list[dict]:
    """Soruya benzeyen, öğrenci listesinde görünen SSS başlıkları (en benzer önce).

    Dil modeli (Groq) yanıt veremediğinde kullanılır. O durumda iki sorunun aynı
    olup olmadığına karar verilemez; yalnızca embedding benzerliği vardır ve bu
    yanıltabilir ("İME ne zaman bitiyor?" başvuru tarihi başlığına 0.82 verdi).
    Bu yüzden sonuçlar cevap olarak değil, öğrencinin seçeceği öneriler olarak sunulur.
    """
    distance = FaqItem.question_embedding.cosine_distance(query_vec)
    rows = (
        db.query(FaqItem, distance)
        .filter(FaqItem.is_approved.is_(True), distance <= 1 - SUGGESTION_MIN_SIMILARITY)
        .order_by(distance)
        .limit(MAX_SUGGESTIONS * 3)  # bayat olanlar elenince yine de yeterince kalsın
        .all()
    )
    if not rows:
        return []
    active_doc_ids, template_paths, fingerprint = current_state(db)
    suggestions: list[dict] = []
    best_similarity = None
    for item, dist in rows:
        if not _is_publicly_visible(item, active_doc_ids, template_paths, fingerprint):
            continue
        similarity = 1 - float(dist)
        if best_similarity is None:
            best_similarity = similarity
        elif best_similarity - similarity > SUGGESTION_MAX_GAP:
            break
        suggestions.append(_public_faq_dict(item))
        if len(suggestions) == MAX_SUGGESTIONS:
            break
    return suggestions
