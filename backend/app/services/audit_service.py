"""Yönetici işlem kaydı: kim, ne zaman, ne yaptı (AdminAuditLog)."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.models.document import AdminAuditLog, AdminUser


def record(db: Session, user: AdminUser, action: str, target: str | None = None) -> None:
    """İşlemi kaydeder; çağıranın commit'iyle birlikte yazılır (işlem geri alınırsa
    kaydı da kalmaz). target'a öğrencinin yazdığı metin konmaz, yalnızca kayıt no."""
    db.add(
        AdminAuditLog(
            user_id=user.id, user_name=str(user.name)[:120], action=action,
            target=target[:300] if target else None, created_at=datetime.utcnow(),
        )
    )


def list_entries(db: Session, limit: int, offset: int) -> tuple[int, list[AdminAuditLog]]:
    query = db.query(AdminAuditLog)
    rows = query.order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc())
    return query.count(), rows.offset(offset).limit(limit).all()
