"""Aktif İME takviminin tarihleri (/calendar): öğrenci arayüzündeki süreç çubuğu."""

from fastapi import APIRouter, HTTPException

from app.api.deps import DbSession
from app.services.calendar_service import active_calendar

router = APIRouter()


@router.get("/calendar")
def calendar(db: DbSession):
    data = active_calendar(db)
    if data is None:
        raise HTTPException(status_code=404, detail="Aktif İME takvimi yok.")
    return data
