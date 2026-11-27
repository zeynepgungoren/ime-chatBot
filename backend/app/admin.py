"""Yönetici API'si: soru analizi, SSS yönetimi ve gece görevi.

Erişim .env'deki ADMIN_TOKEN ile korunur ("Authorization: Bearer <token>").
ADMIN_TOKEN tanımlı değilse yönetici uçları tamamen kapalıdır (404).
"""

import json
import os
import secrets
from datetime import datetime, timedelta
from typing import Annotated

from app.core.database import get_db
from app.core.rate_limit import SlidingWindowRateLimiter
from app.models.document import FaqItem, NightlyRun, QuestionLog
from app.scripts.nightly import NightlyAlreadyRunning, is_nightly_running, run_nightly
from app.services.faq_service import current_state, normalize_question, is_stale
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlalchemy.orm import Session

# Yanlış token denemeleri: IP başına 10 dakikada en fazla 10
_failed_logins = SlidingWindowRateLimiter([(600, 10)])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "bilinmiyor"


def require_admin(request: Request) -> None:
    expected = os.getenv("ADMIN_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=404)
    ip = _client_ip(request)
    if _failed_logins.check(ip, record=False) is not None:
        raise HTTPException(status_code=429, detail="Çok fazla hatalı deneme. 10 dakika sonra tekrar deneyin.")
    auth = request.headers.get("Authorization", "")
    token = auth.removeprefix("Bearer ").strip()
    if not token or not secrets.compare_digest(token.encode(), expected.encode()):
        _failed_logins.check(ip)  # başarısız denemeyi say
        raise HTTPException(status_code=401, detail="Geçersiz yönetici anahtarı.")


router = APIRouter(prefix="/admin/api", dependencies=[Depends(require_admin)], tags=["yönetici"])
DbSession = Annotated[Session, Depends(get_db)]


def _run_dict(run: NightlyRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.id,
        "trigger": run.trigger,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "has_error": run.has_error,
        "report": json.loads(run.report) if run.report else None,
    }


@router.get("/summary")
def summary(db: DbSession, days: int = Query(14, ge=1, le=90)):
    """Genel sayılar ve son günlerin günlük soru dağılımı."""
    total, answered = db.query(
        func.count(QuestionLog.id),
        func.coalesce(func.sum(case((QuestionLog.is_answered, 1), else_=0)), 0),
    ).one()

    since = datetime.utcnow().date() - timedelta(days=days - 1)
    day = func.date(QuestionLog.created_at)
    rows = (
        db.query(day, func.count(QuestionLog.id), func.sum(case((QuestionLog.is_answered, 1), else_=0)))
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

    faq_total = db.query(func.count(FaqItem.id)).scalar()
    faq_hidden = db.query(func.count(FaqItem.id)).filter(FaqItem.is_approved.is_(False)).scalar()
    last_run = db.query(NightlyRun).order_by(NightlyRun.started_at.desc()).first()

    return {
        "questions": {"total": total, "answered": int(answered), "unanswered": total - int(answered)},
        "daily": daily,
        "faq": {"total": faq_total, "hidden": faq_hidden},
        "last_nightly_run": _run_dict(last_run),
        "nightly_running": is_nightly_running(),
    }


@router.get("/unanswered")
def unanswered(db: DbSession, days: int = Query(30, ge=1, le=365)):
    """Botun cevaplayamadığı sorular; aynı yazılmış olanlar birleştirilir.
    Komisyona yönergede/duyurularda neyin eksik olduğunu gösterir."""
    since = datetime.utcnow() - timedelta(days=days)
    logs = (
        db.query(QuestionLog)
        .filter(QuestionLog.is_answered.is_(False), QuestionLog.created_at >= since)
        .order_by(QuestionLog.created_at.desc())
        .limit(1000)
        .all()
    )
    grouped: dict[str, dict] = {}
    for log in logs:
        key = normalize_question(str(log.question))
        if key in grouped:
            grouped[key]["count"] += 1
        else:
            grouped[key] = {"question": log.question, "count": 1, "last_asked_at": log.created_at}
    # En çok sorulan üstte; eşitlikte en son sorulan üstte
    return sorted(grouped.values(), key=lambda g: (-g["count"], -g["last_asked_at"].timestamp()))


@router.get("/faq")
def admin_faq(db: DbSession):
    """Bütün SSS başlıkları (gizliler ve bayat olanlar dahil)."""
    active_doc_ids, template_paths = current_state(db)
    items = db.query(FaqItem).order_by(FaqItem.ask_count.desc(), FaqItem.id).all()
    return [
        {
            "id": f.id,
            "category": f.category,
            "question": f.question,
            "answer": f.answer,
            "ask_count": f.ask_count,
            "is_approved": f.is_approved,
            "is_stale": is_stale(f, active_doc_ids, template_paths),
            "updated_at": f.updated_at,
            "last_asked_at": f.last_asked_at,
        }
        for f in items
    ]


class FaqUpdate(BaseModel):
    is_approved: bool


@router.patch("/faq/{faq_id}")
def update_faq(faq_id: int, payload: FaqUpdate, db: DbSession):
    """SSS başlığını gizler (is_approved=false) veya yeniden gösterir."""
    item = db.get(FaqItem, faq_id)
    if item is None:
        raise HTTPException(status_code=404, detail="SSS başlığı bulunamadı.")
    item.is_approved = payload.is_approved
    db.commit()
    return {"id": item.id, "is_approved": item.is_approved}


@router.get("/nightly-runs")
def nightly_runs(db: DbSession, limit: int = Query(20, ge=1, le=100)):
    runs = db.query(NightlyRun).order_by(NightlyRun.started_at.desc()).limit(limit).all()
    return [_run_dict(r) for r in runs]


def _run_manually() -> None:
    try:
        run_nightly(trigger="elle")
    except NightlyAlreadyRunning:
        pass


@router.post("/nightly/run", status_code=202)
def trigger_nightly(background_tasks: BackgroundTasks):
    """Gece görevini hemen (arka planda) başlatır."""
    if is_nightly_running():
        raise HTTPException(status_code=409, detail="Gece görevi zaten çalışıyor.")
    background_tasks.add_task(_run_manually)
    return {"status": "başlatıldı"}
