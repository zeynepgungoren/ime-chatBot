"""Soru kaydı ve 'Sıkça Sorulan Sorular' (SSS) listesi.

İki katman:
1. question_logs: Sorulan her soru ve cevabı /chat sırasında olduğu gibi kaydedilir
   (kişisel veriler gizlenerek). Gizlidir ve silinmez; analiz için kullanılabilir.
2. faq_items: Herkese açık SSS. Cevaplanan her soru, cevap gönderildikten hemen
   sonra arka planda SSS'ye işlenir (record_question). İşlenemeyenleri (ör. Groq
   kotası dolu) ve belgesi değişen başlıkları gece görevi (rebuild_faq) tamamlar:
   - Aynı anlamdaki soruları tek başlıkta toplar (embedding aday bulur, dil modeli
     karar verir). Yalnızca embedding yetmez: "Bilgisayar Müh. kontenjanı kaç?" ile
     "Makine Müh. kontenjanı kaç?" 0.91 benzerlik verirken aynı anlamdaki
     "AGNO şartı nedir?" / "Not ortalamam en az kaç olmalı?" 0.65 verir.
   - Yeni başlık, öğrencinin sorusu olduğu gibi ve botun o soruya verdiği cevapla
     açılır (soru yeniden yazılmaz). Cevabın dayandığı belge o zamandan beri
     değiştiyse cevap güncel belgeyle yeniden üretilir.
   - Dayandığı belge pasife çekilmiş (ör. yeni takvim gelmiş) başlıkların cevabını
     yeniden üretir; artık cevaplanamıyorsa başlığı kaldırır.
   Liste, yeniden üretim beklenirken bile bayat cevap göstermez (list_faq filtresi).

Kullanıcıya ait hiçbir bilgi (IP, kimlik, oturum) saklanmaz.
"""

import logging
import re
import threading
from datetime import datetime

from app.core.database import SessionLocal
from app.models.document import Document, FaqItem, QuestionLog, Template
from app.services.rag_service import (
    answer_question,
    get_groq_client,
    get_groq_model,
    _keyword_in_query,
    tr_lower,
)
from sqlalchemy import func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Bu benzerliğin altındaki sorular kesin farklı kabul edilir. Ölçümde aynı anlamlı
# sorular 0.65'e kadar düştü, bu yüzden eşik geniş tutulur; kesin kararı dil modeli verir.
DUPLICATE_CANDIDATE_SIMILARITY = 0.60
MAX_DUPLICATE_CANDIDATES = 5
SOURCE_SEPARATOR = "; "

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE_RE = re.compile(r"(?:\+?90[\s-]?)?\(?0?5\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}")
_LONG_NUMBER_RE = re.compile(r"\b\d{7,}\b")  # öğrenci no, TC kimlik no vb.
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+")

SAME_QUESTION_PROMPT = """Sana bir YENİ SORU ve numaralı ADAY SORULAR verilecek.
Hangi adayların yeni soruyla AYNI bilgiyi istediğine karar ver.
- Farklı yazılmış ama aynı cevabı gerektiren sorular AYNIDIR. Selamlaşma, öğrenci
  numarası, sınıf gibi kişisel ekler soruyu farklı yapmaz; "İME" kelimesinin
  yazılıp yazılmaması da farklı yapmaz (bütün sorular İME hakkındadır).
  (örn. "Başvuru formunu en geç ne zaman teslim etmeliyim?" ile "İME başvuru formu
  son teslim tarihi ne zaman?" AYNIDIR; "AGNO kaç olmalı?" ile "Not ortalamam en az
  kaç olmalı?" AYNIDIR).
- Farklı bölüm, farklı süreç adımı (başvuru, itiraz, ilan, başlangıç, bitiş gibi),
  farklı belge veya farklı koşul soran sorular FARKLIDIR
  (örn. "Bilgisayar Müh. kontenjanı" ile "Makine Müh. kontenjanı" FARKLIDIR;
  "İME ne zaman başlıyor" ile "İME ne zaman bitiyor" FARKLIDIR).
Yalnızca aynı olan adayların numaralarını virgülle yaz (örn. "2" veya "1,3").
Hiçbiri aynı değilse yalnızca "YOK" yaz."""


# ----------------------------------------------------------------- yardımcılar


def _mask_plain(text: str) -> str:
    text = _EMAIL_RE.sub("[gizlendi]", text)
    text = _PHONE_RE.sub("[gizlendi]", text)
    return _LONG_NUMBER_RE.sub("[gizlendi]", text)


def mask_personal_data(text: str) -> str:
    """E-posta, telefon ve uzun numaraları (öğrenci/TC no) gizler.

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


# Konu grupları ve anahtar kelimeleri (kelime başında aranır; Türkçe ekler kabul:
# "başvur" -> "başvurabilir", "rapor" -> "raporlu"). Eşit puanda listede önce gelen kazanır.
# Öğrencilerin en çok sorduğu konular ayrı grup; geri kalan her şey "Diğer".
# "Diğer"in anahtar kelimeleri, bu konulardaki soruların cevaptaki kelimeler
# yüzünden yanlış gruba düşmesini önler ("ime nedir" cevabında "işletme" geçer).
DEFAULT_TOPIC = "Diğer"
TOPICS: list[tuple[str, tuple[str, ...]]] = [
    ("Başvuru ve Kontenjan", ("başvur", "şart", "agno", "ortalama", "kimler", "disiplin", "katılabil", "kontenjan", "kaç kişi", "kaç öğrenci")),
    ("Takvim ve Tarihler", ("tarih", "ne zaman", "takvim", "dönem", "başlı", "bitiyor", "biter", "son gün", "güz", "bahar")),
    ("İşletme", ("işletme", "firma", "şirket", "anlaşmalı", "kuruluş", "kurum", "işyeri", "iş yeri", "mentör", "yurt dışı", "yurtdışı")),
    ("Devamsızlık", ("devamsız", "izin", "raporlu", "sağlık raporu", "mazeret", "gitmedim", "gidemedim")),
    ("Raporlar ve Belgeler", ("rapor", "şablon", "poster", "sunum", "form", "indir")),
    (DEFAULT_TOPIC, ("sigorta", "sgk", "maaş", "ücret", "not", "başar", "değerlendir", "danışman", "tekrar", "yönerge", "nedir", "ne demek", "amacı")),
]


def _best_topic(text: str) -> str | None:
    text = tr_lower(text)
    scores = [
        (sum(_keyword_in_query(k, text) for k in keywords), -i, name)
        for i, (name, keywords) in enumerate(TOPICS)
    ]
    score, _, name = max(scores)
    return name if score else None


def categorize(question: str, answer: str = "") -> str:
    """Konu grubu, sorunun içeriğine göre belirlenir (hangi belgeden cevaplandığına
    göre değil). Soruda ipucu yoksa ("ime yönergesi" gibi kısa sorular) cevaba bakılır."""
    return _best_topic(question) or _best_topic(answer) or DEFAULT_TOPIC


def _chat(system_prompt: str, user_content: str) -> str:
    completion = get_groq_client().chat.completions.create(
        model=get_groq_model(),
        temperature=0,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    )
    return (completion.choices[0].message.content or "").strip()


def find_same_questions(question: str, candidates: list[str]) -> list[int]:
    """Adaylardan yeni soruyla aynı olanların indekslerini tek çağrıda bulur."""
    if not candidates:
        return []
    numbered = "\n".join(f"{i}. {c}" for i, c in enumerate(candidates, start=1))
    verdict = _chat(SAME_QUESTION_PROMPT, f"YENİ SORU: {question}\n\nADAY SORULAR:\n{numbered}")
    picked = {int(n) for n in re.findall(r"\d+", verdict)}
    return [i - 1 for i in sorted(picked) if 1 <= i <= len(candidates)]


def are_same_question(q1: str, q2: str) -> bool:
    return find_same_questions(q1, [q2]) == [0]


# ----------------------------------------------------------- /chat: kayıt


def record_question(question: str, result: dict, query_vec: list[float]) -> None:
    """/chat'ten, cevap gönderildikten sonra arka planda çağrılır: soruyu kaydeder
    ve hemen SSS'ye işler. Hata sohbeti etkilemez."""
    log_id = log_question(question, result, query_vec)
    if log_id is not None:
        add_to_faq(log_id)


def log_question(question: str, result: dict, query_vec: list[float]) -> int | None:
    """Soru-cevabı question_logs'a ekler, kaydın id'sini döndürür (hata olursa None).
    Dil modeli çağrısı yapmaz."""
    db = SessionLocal()
    try:
        log = QuestionLog(
            question=mask_personal_data(question),
            answer=mask_personal_data(result["answer"]),
            sources=SOURCE_SEPARATOR.join(result["sources"]) or None,
            question_embedding=query_vec,
            is_answered=is_publishable(result["answer"], result["sources"], result["templates"]),
        )
        db.add(log)
        db.commit()
        return log.id  # type: ignore[return-value]
    except Exception:
        db.rollback()
        logger.exception("Soru kaydedilemedi")
        return None
    finally:
        db.close()


# Aynı anda gelen iki soru (veya gece görevi) aynı başlığı iki kez açmasın
_faq_lock = threading.Lock()


def add_to_faq(log_id: int) -> None:
    """Kaydı hemen SSS'ye işler: aynı soru başlığı varsa ona ekler, yoksa yeni
    başlık açar. Başarısız olursa (ör. Groq kotası dolu) kayıt işlenmemiş kalır
    ve gece görevi onu yeniden dener."""
    with _faq_lock:
        db = SessionLocal()
        try:
            log = db.get(QuestionLog, log_id)
            if log is None or log.clustered_at is not None:
                return
            _cluster_log(db, log, {"processed_logs": 0, "new_items": 0})
            if log.faq_id is not None:
                _recount(db, only_faq_id=log.faq_id)  # type: ignore[arg-type]
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Soru SSS'ye işlenemedi; gece görevinde yeniden denenecek")
        finally:
            db.close()


# ------------------------------------------------------- gece görevi: SSS üretimi


def _apply_answer(item: FaqItem, result: dict) -> None:
    item.answer = result["answer"]
    item.reference_article = SOURCE_SEPARATOR.join(result["sources"]) or None
    item.source_document_ids = result["source_document_ids"] or None
    item.category = categorize(str(item.question), result["answer"])
    item.updated_at = datetime.utcnow()


def current_state(db: Session) -> tuple[set[int], set[str]]:
    active_docs = db.query(Document.id, Document.source_url).filter(Document.is_active.is_(True)).all()
    active_doc_ids = {d.id for d in active_docs}
    # Cevaplardaki bağlantılar: şablonlar ve güncel yönerge/takvim PDF'leri
    template_paths = {str(t.file_path) for t in db.query(Template.file_path)}
    template_paths |= {str(d.source_url) for d in active_docs if d.source_url}
    return active_doc_ids, template_paths


def is_stale(item: FaqItem, active_doc_ids: set[int], template_paths: set[str]) -> bool:
    """Cevap, artık aktif olmayan bir belgeye veya kaldırılmış bir şablon
    bağlantısına dayanıyorsa bayattır."""
    if any(doc_id not in active_doc_ids for doc_id in (item.source_document_ids or [])):
        return True
    return any(url.rstrip(".,;") not in template_paths for url in _URL_RE.findall(str(item.answer)))


def _refresh_stale_items(db: Session, stats: dict) -> None:
    active_doc_ids, template_paths = current_state(db)
    for item in db.query(FaqItem).all():
        if not is_stale(item, active_doc_ids, template_paths):
            continue
        if item.is_manual:
            # Yöneticinin cevabı ezilmez; yönetici ekranında "gözden geçirilmeli" görünür
            stats["needs_review"] += 1
            continue
        result = answer_question(db, str(item.question), list(item.question_embedding))
        if is_publishable(result["answer"], result["sources"], result["templates"]):
            _apply_answer(item, result)
            stats["refreshed"] += 1
        else:
            db.delete(item)  # Güncel belgelerle artık cevaplanamıyor
            stats["removed"] += 1
    db.flush()


def _find_matching_faq(db: Session, question: str, query_vec: list[float]) -> FaqItem | None:
    distance = FaqItem.question_embedding.cosine_distance(query_vec)
    candidates = (
        db.query(FaqItem)
        .filter(distance <= 1 - DUPLICATE_CANDIDATE_SIMILARITY)
        .order_by(distance)
        .limit(MAX_DUPLICATE_CANDIDATES)
        .all()
    )
    normalized = normalize_question(question)
    for c in candidates:
        if normalize_question(str(c.question)) == normalized:
            return c
    same = find_same_questions(question, [str(c.question) for c in candidates])
    return candidates[same[0]] if same else None


def _source_doc_types(sources: list[str]) -> set[str]:
    """Kaynak adlarından belge türleri ("…Takvimi" -> takvim, "…Yönergesi" -> yonerge)."""
    types = set()
    for source in sources:
        if "Takvim" in source:
            types.add("takvim")
        elif "Yönerge" in source:
            types.add("yonerge")
    return types


def _answer_from_log(db: Session, log: QuestionLog) -> tuple[dict, bool]:
    """Botun bu soruya verdiği cevap, SSS başlığına yazılacak biçimde.

    İkinci değer: cevabın dayandığı belgelerden biri soru sorulduktan sonra
    değişti mi (yeni yönerge/takvim). Öyleyse cevap güncel olmayabilir.
    """
    sources = str(log.sources).split(SOURCE_SEPARATOR) if log.sources else []
    types = _source_doc_types(sources)
    docs = (
        db.query(Document.id, Document.created_at)
        .filter(Document.doc_type.in_(types), Document.is_active.is_(True))
        .all()
        if types
        else []
    )
    outdated = any(d.created_at and log.created_at and d.created_at > log.created_at for d in docs)
    result = {
        "answer": log.answer,
        "sources": sources,
        # Kaynaksız ama bağlantı veren cevaplar (şablonlar) "Belgeler" kategorisine girer
        "templates": [{"file_path": url} for url in _URL_RE.findall(str(log.answer))],
        "source_document_ids": [] if outdated else sorted(d.id for d in docs),
    }
    return result, outdated


def _new_item_from_log(log: QuestionLog, result: dict, is_approved: bool) -> FaqItem:
    """Öğrencinin sorusu olduğu gibi başlık olur (yeniden yazılmaz)."""
    now = datetime.utcnow()
    item = FaqItem(
        question=log.question,
        question_embedding=list(log.question_embedding) if log.question_embedding is not None else None,
        is_approved=is_approved,
        ask_count=1,
        created_at=now,
        last_asked_at=log.created_at,
    )
    _apply_answer(item, result)
    return item


def _create_faq_item(db: Session, log: QuestionLog, stats: dict) -> FaqItem | None:
    """Kayıttan yeni başlık: öğrencinin sorusu ve botun ona verdiği cevap.
    Cevabın dayandığı belge o zamandan beri değiştiyse cevap güncel belgeyle yeniden üretilir."""
    result, outdated = _answer_from_log(db, log)
    if outdated:
        result = answer_question(db, str(log.question), list(log.question_embedding))
    if not is_publishable(result["answer"], result["sources"], result["templates"]):
        return None

    item = _new_item_from_log(log, result, is_approved=True)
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
        _cluster_log(db, log, stats)


def _cluster_log(db: Session, log: QuestionLog, stats: dict) -> None:
    """Cevaplanan soruyu aynı sorunun başlığına ekler ya da yeni başlık açar.
    Cevaplanamayan sorular SSS'ye girmez, yalnızca işlendi olarak işaretlenir."""
    if log.is_answered:
        vec = list(log.question_embedding)
        item = _find_matching_faq(db, str(log.question), vec) or _create_faq_item(db, log, stats)
        if item is not None:
            log.faq_id = item.id
    log.clustered_at = datetime.utcnow()
    stats["processed_logs"] += 1
    db.flush()


def _recount(db: Session, only_faq_id: int | None = None) -> None:
    """Başlıkların soru sayısını ve son sorulma zamanını yeniden hesaplar
    (only_faq_id verilirse yalnızca o başlığın)."""
    logs = db.query(QuestionLog.faq_id, func.count(QuestionLog.id), func.max(QuestionLog.created_at))
    items = db.query(FaqItem)
    if only_faq_id is not None:
        logs = logs.filter(QuestionLog.faq_id == only_faq_id)
        items = items.filter(FaqItem.id == only_faq_id)
    stats = {
        faq_id: (count, last)
        for faq_id, count, last in logs.filter(QuestionLog.faq_id.isnot(None)).group_by(QuestionLog.faq_id)
    }
    for item in items:
        count, last = stats.get(item.id, (0, item.last_asked_at))
        item.ask_count = count or 1
        item.last_asked_at = last


def rebuild_faq() -> dict:
    """SSS'yi günceller: bayat cevapları yeniler, gün içinde işlenemeyen soruları
    başlıklara dağıtır, sayıları yeniden hesaplar. Gece görevi ve elle çalıştırma için."""
    stats = {"refreshed": 0, "removed": 0, "processed_logs": 0, "new_items": 0, "needs_review": 0}
    with _faq_lock:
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
    item.category = categorize(str(item.question), answer)
    item.is_manual = True
    item.edited_at = datetime.utcnow()
    item.updated_at = item.edited_at
    item.source_document_ids = current_versions_of(db, list(item.source_document_ids or [])) or None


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
        result, outdated = _answer_from_log(db, log)
        # Cevaplanamayan sorunun bot cevabı ("hüküm yok") ve belgesi değişmiş eski
        # cevap yayınlanmaz; yönetici kendi cevabını yazınca görünür olur
        item = _new_item_from_log(log, result, is_approved=bool(log.is_answered) and not outdated)
        db.add(item)
        db.flush()
    log.faq_id = item.id
    log.clustered_at = log.clustered_at or datetime.utcnow()
    db.flush()
    return item


def restore_bot_answer(db: Session, item: FaqItem) -> bool:
    """Yönetici cevabını bırakıp cevabı güncel belgelerden yeniden üretir.
    Güncel belgelerle cevap üretilemiyorsa hiçbir şeyi değiştirmez ve False döner."""
    result = answer_question(db, str(item.question), list(item.question_embedding))
    if not is_publishable(result["answer"], result["sources"], result["templates"]):
        return False
    _apply_answer(item, result)
    item.is_manual = False
    item.edited_at = None
    return True


# ---------------------------------------------------------------- /faq: liste


def list_faq(db: Session) -> list[dict]:
    """Herkese açık liste (ana sayfada "Sorulan Sorular"): en çok sorulan en üstte,
    eşitlikte en son sorulan. Arayüz "En son sorulan" sıralamasını kendisi yapar.

    Dayandığı belge değişmiş (bayat) başlıklar, gece görevi cevaplarını
    yenileyene kadar gösterilmez. Yöneticinin yazdığı cevaplar bu durumda da
    görünür kalır (yönetici ekranında gözden geçirilmesi istenir).
    """
    active_doc_ids, template_paths = current_state(db)
    items = (
        db.query(FaqItem)
        .filter(FaqItem.is_approved.is_(True))
        .order_by(FaqItem.ask_count.desc(), FaqItem.last_asked_at.desc().nulls_last())
        .all()
    )
    return [
        _public_faq_dict(f)
        for f in items
        if _is_publicly_visible(f, active_doc_ids, template_paths)
    ]


def _is_publicly_visible(item: FaqItem, active_doc_ids: set[int], template_paths: set[str]) -> bool:
    return bool(item.is_manual) or not is_stale(item, active_doc_ids, template_paths)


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
    active_doc_ids, template_paths = current_state(db)
    suggestions: list[dict] = []
    best_similarity = None
    for item, dist in rows:
        if not _is_publicly_visible(item, active_doc_ids, template_paths):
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
