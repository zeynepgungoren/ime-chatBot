"""Aktif İME takviminden tarihleri çıkarır (öğrenci arayüzündeki süreç çubuğu için).

Takvim belgesi, ingest sırasında her tarih ayrı bir parça olacak şekilde kaydedilir:
ilk satır ortak başlık (yıl, yarıyıl, güncelleme tarihi, "İME Yapılacak Tarihler
08 Şubat - 09 Haziran 2027"), sonraki satır "<olay>: <gün> <ay> <yıl>". Buradan
olaylar, İME dönemi ve olayların gruplandığı süreç adımları üretilir.
"""

import re
from datetime import date

from sqlalchemy.orm import Session

from app.core.text import tr_lower
from app.models.document import Document, DocumentChunk

MONTHS = {
    "ocak": 1, "şubat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "haziran": 6,
    "temmuz": 7, "ağustos": 8, "eylül": 9, "ekim": 10, "kasım": 11, "aralık": 12,
}  # fmt: skip

_WORD = r"[A-Za-zÇĞİÖŞÜçğıöşü]+"
_EVENT_RE = re.compile(rf"^(.+?)\s*:\s*(\d{{1,2}})\s+({_WORD})\s+(\d{{4}})\s*$")
_PERIOD_RE = re.compile(
    rf"İME Yapılacak Tarihler\s+(\d{{1,2}})\s+({_WORD})(?:\s+(\d{{4}}))?\s*[-–]\s*(\d{{1,2}})\s+({_WORD})\s+(\d{{4}})"
)
_UPDATED_RE = re.compile(r"Güncelleme:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})")
_TERM_RE = re.compile(r"(GÜZ|BAHAR|YAZ)\s+YARIYILI", re.IGNORECASE)

# Süreç adımları: olay başlığı ilk uyan adıma düşer (sıra önemli: "İME Başvurusu
# Kabul Olan ... İlanı" başvuru değil sonuç adımıdır)
PHASES = [
    ("basvuru", "Başvuru", ("başvuru form", "teslim")),
    ("sonuc", "Sonuç ve itiraz", ("ilan", "itiraz")),
    ("isletme", "İşletme onayı", ("işletme",)),
]
IME_PHASE = ("ime", "İME dönemi")


def _date(day: str, month: str, year: str) -> date | None:
    m = MONTHS.get(tr_lower(month))
    if not m:
        return None
    try:
        return date(int(year), m, int(day))
    except ValueError:
        return None


def parse_calendar(texts: list[str]) -> dict:
    """Takvim parçalarının metninden olayları, İME dönemini ve süreç adımlarını çıkarır."""
    events: dict[tuple[date, str], dict] = {}
    period: tuple[date, date] | None = None
    updated: date | None = None
    term = ""

    for text in texts:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            continue
        header = lines[0]
        if period is None and (m := _PERIOD_RE.search(header)):
            end = _date(m[4], m[5], m[6])
            start = _date(m[1], m[2], m[3] or m[6])
            if start and end:
                period = (start, end)
        if updated is None and (m := _UPDATED_RE.search(header)):
            updated = date(int(m[3]), int(m[2]), int(m[1]))
        if not term and (m := _TERM_RE.search(header)):
            term = m[1].capitalize()
        for line in lines[1:]:
            m = _EVENT_RE.match(line)
            if not m:
                continue
            when = _date(m[2], m[3], m[4])
            if when:
                # Başlığın taşan kısmı ("(Bahar Yarıyılı Ders Dönemi) ...") olay adına karışmasın
                title = re.sub(r"^\([^)]*\)\s*", "", m[1].strip())
                events[(when, title)] = {"date": when.isoformat(), "title": title}

    ordered = [events[k] for k in sorted(events)]
    phases: dict[str, dict] = {}
    for ev in ordered:
        lower = tr_lower(ev["title"])
        for key, label, words in PHASES:
            if any(w in lower for w in words):
                ph = phases.setdefault(key, {"key": key, "label": label, "start": ev["date"], "end": ev["date"]})
                ph["start"] = min(ph["start"], ev["date"])
                ph["end"] = max(ph["end"], ev["date"])
                break
    phase_list = sorted(phases.values(), key=lambda p: p["end"])
    if period:
        phase_list.append(
            {"key": IME_PHASE[0], "label": IME_PHASE[1], "start": period[0].isoformat(), "end": period[1].isoformat()}
        )

    return {
        "term": term,
        "updated": updated.isoformat() if updated else None,
        "ime_start": period[0].isoformat() if period else None,
        "ime_end": period[1].isoformat() if period else None,
        "events": ordered,
        "phases": phase_list,
    }


def active_calendar(db: Session) -> dict | None:
    """Aktif takvim belgesinin tarihleri; aktif takvim yoksa None."""
    doc = (
        db.query(Document)
        .filter(Document.doc_type == "takvim", Document.is_active.is_(True))
        .order_by(Document.id.desc())
        .first()
    )
    if doc is None:
        return None
    chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.id).all()
    result = parse_calendar([str(c.content) for c in chunks])
    return {"academic_year": doc.academic_year, **result}
