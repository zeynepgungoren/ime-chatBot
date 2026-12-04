"""Mevcut SSS başlıklarını düzenler: soru metinlerini temizler, kategorileri konuya
göre yeniden belirler ve aynı soruyu soran başlıkları birleştirir.

İki adımda çalışır; önce plan çıkarılır ve gözden geçirilir, sonra uygulanır:
    python -m app.scripts.tidy_faq --plan plan.json     # veritabanını değiştirmez
    python -m app.scripts.tidy_faq --apply plan.json

Plan aşaması dil modelini (Groq) her görünür başlık için bir-iki kez çağırır. Plan
JSON'u elle düzeltilebilir: "new" (soru metni), "category", "merge_into" (birleşeceği
başlık no) ve "hide" (true: başlık silinmeden SSS'de gizlenir).
Cevaplara dokunulmaz; gizli (onaysız) başlıklar olduğu gibi kalır.
Birleştirmede yönetici/komisyon cevabı olan başlık korunur; silinen başlığın soru
kayıtları ve iletilen soruları korunan başlığa bağlanır.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from app.core.database import SessionLocal  # noqa: E402
from app.models.document import FaqItem, ForwardedQuestion, QuestionLog  # noqa: E402
from app.services.faq_service import (  # noqa: E402
    DUPLICATE_CANDIDATE_SIMILARITY,
    MAX_DUPLICATE_CANDIDATES,
    _recount,
    canonicalize_question,
    categorize,
    find_same_questions,
    normalize_question,
)
from app.services.rag_service import COMMISSION_SOURCE, embed_query  # noqa: E402


def _priority(item: FaqItem) -> tuple:
    """Birleştirmede korunacak başlık önce gelir: komisyon cevabı, yönetici cevabı,
    en çok sorulan."""
    return (
        item.reference_article != COMMISSION_SOURCE,
        not item.is_manual,
        -(item.ask_count or 0),
        item.id,
    )


def make_plan() -> list[dict]:
    db = SessionLocal()
    try:
        items = sorted(db.query(FaqItem).filter(FaqItem.is_approved.is_(True)).all(), key=_priority)
        kept: list[tuple[dict, np.ndarray]] = []
        plan = []
        for item in items:
            old = str(item.question)
            new = canonicalize_question(old, str(item.answer or "") or None)
            vec = np.asarray(embed_query(new))
            entry = {"id": item.id, "old": old, "new": new, "category": categorize(new),
                     "is_manual": bool(item.is_manual), "merge_into": None, "hide": False}

            sims = [(float(vec @ kvec), k) for k, kvec in kept]
            cands = sorted((s for s in sims if s[0] >= DUPLICATE_CANDIDATE_SIMILARITY),
                           key=lambda s: -s[0])[:MAX_DUPLICATE_CANDIDATES]
            same = [k for _, k in cands if normalize_question(k["new"]) == normalize_question(new)]
            if not same and cands:
                picked = find_same_questions(new, [k["new"] for _, k in cands])
                same = [cands[i][1] for i in picked]
            if same:
                entry["merge_into"] = same[0]["id"]
            else:
                kept.append((entry, vec))
            plan.append(entry)
            mark = f"  -> #{entry['merge_into']} ile birleşir" if entry["merge_into"] else ""
            print(f"#{item.id} [{entry['category']}] {old!r} => {new!r}{mark}", flush=True)
        return plan
    finally:
        db.close()


def apply_plan(plan: list[dict]) -> None:
    db = SessionLocal()
    try:
        for entry in plan:
            item = db.get(FaqItem, entry["id"])
            if item is None:
                continue
            if entry.get("hide"):
                item.is_approved = False  # silinmez; yönetici ekranından yeniden gösterilebilir
                continue
            target = entry["merge_into"]
            if target is not None:
                db.query(QuestionLog).filter(QuestionLog.faq_id == item.id).update({"faq_id": target})
                db.query(ForwardedQuestion).filter(ForwardedQuestion.faq_id == item.id).update(
                    {"faq_id": target})
                db.delete(item)
                continue
            if entry["new"] != item.question:
                item.question = entry["new"]
                item.question_embedding = embed_query(entry["new"])
            item.category = entry["category"]
        db.flush()
        _recount(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    merged = sum(1 for e in plan if e["merge_into"])
    hidden = sum(1 for e in plan if e.get("hide"))
    print(f"{len(plan) - merged - hidden} başlık güncellendi, {merged} kopya birleştirildi, "
          f"{hidden} başlık gizlendi.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--plan", type=Path, help="planı bu dosyaya yaz (veritabanı değişmez)")
    group.add_argument("--apply", type=Path, help="bu plan dosyasını uygula")
    args = parser.parse_args()
    if args.plan:
        plan = make_plan()
        args.plan.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Plan yazıldı: {args.plan}")
    else:
        apply_plan(json.loads(args.apply.read_text(encoding="utf-8")))


if __name__ == "__main__":
    sys.exit(main())
