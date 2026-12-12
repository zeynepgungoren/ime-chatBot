"""Arayüz sayfaları ve sağlık kontrolü."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.api.deps import admin_enabled

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
# React arayüzünün derlenmiş hâli (frontend/ içinde `npm run build`); yoksa eski arayüz
WEB_INDEX = STATIC_DIR / "web" / "index.html"

router = APIRouter(include_in_schema=False)


@router.get("/")
def index():
    """Öğrenci arayüzü (sohbet + Sıkça Sorulan Sorular)."""
    if WEB_INDEX.exists():
        return FileResponse(WEB_INDEX)
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/admin")
def admin_page():
    """Yönetici ekranı. Veriler /admin/api altından ADMIN_TOKEN ile alınır."""
    if not admin_enabled():
        raise HTTPException(status_code=404)
    return FileResponse(STATIC_DIR / "admin.html")


@router.get("/health")
def health_check():
    return {"status": "ok"}
