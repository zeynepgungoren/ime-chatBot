"""İME Asistanı test soru setini çalıştırır ve sonuçları raporlar.

Kullanım (backend klasöründen):
    python -m eval.run_eval                 # bütün sorular
    python -m eval.run_eval yonerge-agno    # yalnızca belirtilen id'ler
    python -m eval.run_eval --verbose       # geçen soruların cevaplarını da yaz

Gerçek veritabanını ve Groq'u kullanır. Cevap fonksiyonunu doğrudan çağırdığı
için test soruları soru kaydına (question_logs) ve SSS'ye girmez.
Çıkış kodu: hepsi geçerse 0, değilse 1.
"""

import re
import sys
import time
from pathlib import Path

import groq
import yaml
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from app.core.database import SessionLocal  # noqa: E402
from app.services.rag_service import answer_question, condense_question  # noqa: E402

QUESTIONS_FILE = Path(__file__).with_name("questions.yaml")
NO_ANSWER_MARKER = "hüküm bulunmamaktadır"


def _norm(text: str) -> str:
    text = text.replace("İ", "i").replace("I", "ı").lower()
    text = text.replace("’", "'").replace("*", "")  # kalın yazı işaretleri
    text = re.sub(r"\s+", " ", text)  # bölünmez boşluk (NBSP) vb. düz boşluk olsun
    # "2,5" ile "2.5" aynı sayılsın
    return "".join("." if c == "," and i and text[i - 1].isdigit() else c for i, c in enumerate(text))


def _as_group(item) -> list[str]:
    return item if isinstance(item, list) else [item]


def check(case: dict, result: dict) -> list[str]:
    """Başarısız kontrollerin açıklamalarını döndürür (boşsa geçti)."""
    errors = []
    answer = _norm(result["answer"])

    if case.get("unanswerable"):
        if NO_ANSWER_MARKER not in answer:
            errors.append('"hüküm bulunmamaktadır" demesi bekleniyordu')
        if result["sources"]:
            errors.append(f"kaynak verilmemesi bekleniyordu: {result['sources']}")
        return errors

    if NO_ANSWER_MARKER in answer:
        errors.append("cevap verilmesi bekleniyordu, bot 'hüküm yok' dedi")

    for group in case.get("contains", []):
        options = _as_group(group)
        if not any(_norm(str(o)) in answer for o in options):
            errors.append(f"cevapta yok: {' / '.join(map(str, options))}")

    for unwanted in case.get("not_contains", []):
        if _norm(str(unwanted)) in answer:
            errors.append(f"cevapta olmamalı: {unwanted}")

    for group in case.get("sources", []):
        options = _as_group(group)
        if not any(o in s for o in options for s in result["sources"]):
            errors.append(f"kaynak yok: {' / '.join(options)} (gelen: {result['sources']})")

    names = [t["name"] for t in result["templates"]]
    for expected in case.get("templates", []):
        if not any(expected.lower() in n.lower() for n in names):
            errors.append(f"şablon yok: {expected} (gelen: {names})")

    return errors


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    verbose = "--verbose" in sys.argv
    cases = yaml.safe_load(QUESTIONS_FILE.read_text(encoding="utf-8"))
    if args:
        cases = [c for c in cases if c["id"] in args]

    db = SessionLocal()
    failed: list[str] = []
    skipped: list[str] = []
    started = time.monotonic()
    try:
        for i, case in enumerate(cases):
            try:
                # Takip sorusu: API'deki gibi önce bağımsız soruya çevrilir
                question = condense_question(case["question"], case.get("history", []))
                result = answer_question(db, question)
            except groq.RateLimitError as exc:
                # Ücretsiz katmanda günlük token sınırı: kalanları atla, çökme
                skipped = [c["id"] for c in cases[i:]]
                print(f"\nGroq sınırına ulaşıldı, {len(skipped)} soru atlandı: {exc.message[:160]}")
                break
            errors = check(case, result)
            mark = "GEÇTİ " if not errors else "KALDI "
            print(f"{mark} {case['id']}")
            if errors or verbose:
                print(f"        S: {case['question']}")
                if question != case["question"]:
                    print(f"        Bağımsız hâli: {question}")
                print(f"        C: {result['answer'].strip()}")
                print(f"        Kaynak: {result['sources']}")
            for e in errors:
                print(f"        ✗ {e}")
            if errors:
                failed.append(case["id"])
    finally:
        db.close()

    ran = len(cases) - len(skipped)
    print(f"\n{ran - len(failed)}/{ran} geçti ({time.monotonic() - started:.0f} sn)")
    if failed:
        print("Kalanlar:", ", ".join(failed))
    if skipped:
        print("Atlananlar (sonra tekrar çalıştırın):", " ".join(skipped))
    return 1 if failed or skipped else 0


if __name__ == "__main__":
    sys.exit(main())
