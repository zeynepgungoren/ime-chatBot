"""Yönetici ekranı sorguları: genel sayılar ve soru-cevap kayıtlarının listesi."""

from datetime import datetime, timedelta

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from app.models.document import AnswerFeedback, FaqItem, ForwardedQuestion, NightlyRun, QuestionLog
from app.services.forward_service import STATUS_ANSWERED, STATUS_PENDING


def _answered_sum():
    return func.coalesce(func.sum(case((QuestionLog.is_answered, 1), else_=0)), 0)


def summary(db: Session, days: int) -> dict:
    """Genel sayılar ve son `days` günün günlük soru dağılımı."""
    total, answered = db.query(func.count(QuestionLog.id), _answered_sum()).one()

    since = datetime.utcnow().date() - timedelta(days=days - 1)
    day = func.date(QuestionLog.created_at)
    rows = (
        db.query(day, func.count(QuestionLog.id), _answered_sum())
        .filter(QuestionLog.created_at >= since)
        .group_by(day)
        .all()
    )
    by_day = {str(d): (int(n), int(a or 0)) for d, n, a in rows}
    daily = []
    for i in range(days):
        d = str(since + timedelta(days=i))
        n, a = by_day.get(d, (0, 0))
        daily.append({"date": d, "total": n, "answered": a, "unanswered": n - a})

    return {
        "questions": {"total": total, "answered": int(answered), "unanswered": total - int(answered)},
        "daily": daily,
        "faq": {
            "total": db.query(func.count(FaqItem.id)).scalar(),
            "hidden": (
                db.query(func.count(FaqItem.id))
                .filter(FaqItem.is_approved.is_(False), FaqItem.awaiting_approval.is_(False))
                .scalar()
            ),
            "awaiting": (
                db.query(func.count(FaqItem.id)).filter(FaqItem.awaiting_approval.is_(True)).scalar()
            ),
        },
        "forwarded_pending": (
            db.query(func.count(ForwardedQuestion.id))
            .filter(ForwardedQuestion.status == STATUS_PENDING)
            .scalar()
        ),
        "last_nightly_run": db.query(NightlyRun).order_by(NightlyRun.started_at.desc()).first(),
    }


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def find_question_logs(
    db: Session,
    *,
    days: int,
    status: str,
    faq: str,
    search: str,
    limit: int,
    offset: int,
) -> tuple[int, list[QuestionLog]]:
    """Soru kayıtları (en yeni üstte) ve filtreye uyan toplam sayı.

    status: all | answered | unanswered
    faq: all | listed (SSS'de görünen) | hidden (SSS'de gizli) |
    awaiting (yönetici onayı bekliyor) | none (başlığa bağlı değil)
    """
    since = datetime.utcnow() - timedelta(days=days)
    query = db.query(QuestionLog).filter(QuestionLog.created_at >= since)
    if status == "answered":
        query = query.filter(QuestionLog.is_answered.is_(True))
    elif status == "unanswered":
        query = query.filter(QuestionLog.is_answered.is_(False))
    if faq == "none":
        query = query.filter(QuestionLog.faq_id.is_(None))
    elif faq in ("listed", "hidden", "awaiting"):
        query = query.join(FaqItem, QuestionLog.faq_id == FaqItem.id).filter(
            FaqItem.is_approved.is_(faq == "listed"), FaqItem.awaiting_approval.is_(faq == "awaiting")
        )
    if search.strip():
        pattern = f"%{_escape_like(search.strip())}%"
        query = query.filter(
            or_(
                QuestionLog.question.ilike(pattern, escape="\\"),
                QuestionLog.answer.ilike(pattern, escape="\\"),
            )
        )
    total = query.count()
    logs = query.order_by(QuestionLog.created_at.desc()).offset(offset).limit(limit).all()
    return total, logs


def delete_question_copies(db: Session, question: str) -> tuple[int, int]:
    """Silinen soru kaydının başka tablolardaki kopyalarını da siler: aynı metni taşıyan
    geri bildirimler ve cevap beklemeyen iletilen sorular. (silinen, cevap bekleyen)
    sayılarını döndürür; bekleyen soruya dokunulmaz, öğrenci cevap bekliyor."""
    same = db.query(ForwardedQuestion).filter(ForwardedQuestion.question == question)
    deleted = (
        db.query(AnswerFeedback)
        .filter(AnswerFeedback.question == question)
        .delete(synchronize_session=False)
    )
    deleted += same.filter(ForwardedQuestion.status != STATUS_PENDING).delete(synchronize_session=False)
    return deleted, same.filter(ForwardedQuestion.status == STATUS_PENDING).count()


def faqs_by_id(db: Session, ids: set[int]) -> dict[int, FaqItem]:
    if not ids:
        return {}
    return {f.id: f for f in db.query(FaqItem).filter(FaqItem.id.in_(ids))}


def forwards_by_question(db: Session, questions: set[str]) -> dict[str, ForwardedQuestion]:
    """Aynı metinle danışmana iletilmiş sorular; her metin için cevaplanmış olan
    bekleyenden, yenisi eskisinden önce seçilir."""
    found: dict[str, ForwardedQuestion] = {}
    if not questions:
        return found

    def rank(f: ForwardedQuestion):
        return (f.status == STATUS_ANSWERED, f.created_at)

    for fw in db.query(ForwardedQuestion).filter(ForwardedQuestion.question.in_(questions)):
        current = found.get(str(fw.question))
        if current is None or rank(fw) > rank(current):
            found[str(fw.question)] = fw
    return found


def find_forwarded(db: Session, status: str, limit: int) -> list[ForwardedQuestion]:
    """Bekleyenler eskiden yeniye (ilk gelen ilk cevaplansın), diğerleri yeniden eskiye."""
    order = (
        ForwardedQuestion.created_at.asc()
        if status == STATUS_PENDING
        else ForwardedQuestion.created_at.desc()
    )
    return (
        db.query(ForwardedQuestion)
        .filter(ForwardedQuestion.status == status)
        .order_by(order)
        .limit(limit)
        .all()
    )


def nightly_runs(db: Session, limit: int) -> list[NightlyRun]:
    return db.query(NightlyRun).order_by(NightlyRun.started_at.desc()).limit(limit).all()
