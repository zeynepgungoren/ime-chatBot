"""Saklama süresi: eski öğrenci kayıtları silinir, cevap bekleyenler ve SSS kalır."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.services.retention_service as retention
from app.core import config
from app.models.document import (
    AdminAuditLog,
    AdminSession,
    AdminToken,
    AdminUser,
    AnswerFeedback,
    ForwardedQuestion,
    QuestionLog,
)

NOW = datetime(2026, 12, 19)
OLD, NEW = NOW - timedelta(days=400), NOW - timedelta(days=10)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models = [QuestionLog, AnswerFeedback, ForwardedQuestion, AdminUser, AdminSession, AdminToken,
              AdminAuditLog]
    QuestionLog.metadata.create_all(engine, tables=[m.__table__ for m in models])
    make = sessionmaker(bind=engine)
    monkeypatch.setattr(retention, "SessionLocal", make)
    session = make()
    # E-posta: 100 gün bekleyen soru, 40 gün önce gönderilemeyen cevap ve yeni bir soru
    for status, days in (("bekliyor", 100), ("cevaplandi", 40), ("bekliyor", 5)):
        when = NOW - timedelta(days=days)
        session.add(ForwardedQuestion(question="e", status=status, created_at=when, answered_at=when,
                                      email="ogrenci@ornek.invalid"))
    for when in (OLD, NEW):
        session.add(QuestionLog(question="s", answer="c", is_answered=True, created_at=when))
        session.add(AnswerFeedback(rating="genel", comment="y", created_at=when))
        for status in ("bekliyor", "cevaplandi", "kapatildi"):
            session.add(ForwardedQuestion(question="s", status=status, created_at=when))
        session.add(AdminAuditLog(user_name="a", action="b", created_at=when))
    session.commit()
    yield session
    session.close()


def test_old_records_are_deleted_pending_kept(db, monkeypatch):
    monkeypatch.setattr(config, "QUESTION_RETENTION_DAYS", 365)
    monkeypatch.setattr(config, "AUDIT_RETENTION_DAYS", 730)
    stats = retention.delete_expired_records(NOW)
    assert stats == {"silinen_soru": 1, "silinen_geri_bildirim": 1, "silinen_iletilen": 2, "silinen_islem_kaydi": 0,
                     "silinen_eposta": 2}
    assert [q.created_at for q in db.query(QuestionLog)] == [NEW]
    old = db.query(ForwardedQuestion).filter(ForwardedQuestion.created_at == OLD).all()
    assert [f.status for f in old] == ["bekliyor"]


def test_student_email_is_dropped_but_question_stays(db):
    retention.delete_expired_records(NOW)
    rows = db.query(ForwardedQuestion).filter(ForwardedQuestion.question == "e").order_by(
        ForwardedQuestion.created_at).all()
    assert [r.email for r in rows] == [None, None, "ogrenci@ornek.invalid"]
    assert "silindi" in rows[0].email_error and rows[2].email_error is None


def test_zero_keeps_everything(db, monkeypatch):
    monkeypatch.setattr(config, "QUESTION_RETENTION_DAYS", 0)
    monkeypatch.setattr(config, "AUDIT_RETENTION_DAYS", 0)
    monkeypatch.setattr(config, "PENDING_EMAIL_RETENTION_DAYS", 0)
    monkeypatch.setattr(config, "FAILED_EMAIL_RETENTION_DAYS", 0)
    assert retention.delete_expired_records(NOW) == {"silinen_eposta": 0}
    assert db.query(QuestionLog).count() == 2 and db.query(AdminAuditLog).count() == 2


def test_deleting_a_question_removes_its_copies(db):
    from app.services.report_service import delete_question_copies

    db.add(AnswerFeedback(rating="hata", question="Ben Ali", created_at=NEW))
    db.add(AnswerFeedback(rating="hata", question="Başka soru", created_at=NEW))
    for status in ("bekliyor", "cevaplandi", "kapatildi"):
        db.add(ForwardedQuestion(question="Ben Ali", status=status, created_at=NEW))
    db.commit()
    assert delete_question_copies(db, "Ben Ali") == (3, 1)
    left = db.query(ForwardedQuestion).filter(ForwardedQuestion.question == "Ben Ali").all()
    assert [f.status for f in left] == ["bekliyor"]
    assert db.query(AnswerFeedback).filter(AnswerFeedback.question == "Başka soru").count() == 1
