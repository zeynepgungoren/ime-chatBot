"""Arayüz sayfaları ve sağlık kontrolü."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
# React arayüzünün derlenmiş hâli (frontend/ içinde `npm run build`); yoksa eski arayüz
WEB_INDEX = STATIC_DIR / "web" / "index.html"
WEB_ADMIN = STATIC_DIR / "web" / "admin.html"

router = APIRouter(include_in_schema=False)


@router.get("/")
def index():
    """Öğrenci arayüzü (sohbet + Sıkça Sorulan Sorular)."""
    if WEB_INDEX.exists():
        return FileResponse(WEB_INDEX)
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/admin")
def admin_page():
    """Yönetici ekranı. Veriler /admin/api altından, e-posta + şifreyle açılan
    oturumla alınır (admin_auth). Panel React ile yazılıdır (frontend/src/admin)."""
    if WEB_ADMIN.exists():
        return FileResponse(WEB_ADMIN)
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>Yönetici paneli</title>"
        "<p>Yönetici paneli derlenmemiş. <code>frontend</code> klasöründe "
        "<code>npm run build</code> çalıştırın.</p>",
        status_code=503,
    )


@router.get("/health")
def health_check():
    return {"status": "ok"}
