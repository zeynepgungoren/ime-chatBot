"""İki sorunun aynı bilgiyi isteyip istemediğine dil modeli karar verir.

Benzerlik (embedding) yalnızca aday bulur: "Bilgisayar Müh. kontenjanı kaç?" ile
"Makine Müh. kontenjanı kaç?" 0.91 benzerlik verirken aynı anlamdaki "AGNO şartı
nedir?" / "Not ortalamam en az kaç olmalı?" 0.65 verir. SSS'de soruları birleştirme
ve danışman cevabını bağlama ekleme bu kararı kullanır.
"""

import re

from app.services.llm import complete

SAME_QUESTION_PROMPT = """Sana bir YENİ SORU ve numaralı ADAY SORULAR verilecek.
Hangi adayların yeni soruyla AYNI bilgiyi istediğine karar ver.
- Farklı yazılmış ama aynı cevabı gerektiren sorular AYNIDIR. Selamlaşma, öğrenci
  numarası, sınıf gibi kişisel ekler soruyu farklı yapmaz; "İME" kelimesinin
  yazılıp yazılmaması da farklı yapmaz (bütün sorular İME hakkındadır).
  (örn. "Başvuru formunu en geç ne zaman teslim etmeliyim?" ile "İME başvuru formu
  son teslim tarihi ne zaman?" AYNIDIR; "AGNO kaç olmalı?" ile "Not ortalamam en az
  kaç olmalı?" AYNIDIR).
- Farklı bölüm, farklı süreç adımı (başvuru, itiraz, ilan, başlangıç, bitiş gibi),
  farklı belge veya farklı koşul soran sorular FARKLIDIR
  (örn. "Bilgisayar Müh. kontenjanı" ile "Makine Müh. kontenjanı" FARKLIDIR;
  "İME ne zaman başlıyor" ile "İME ne zaman bitiyor" FARKLIDIR).
- Farklı yer veya farklı çalışma biçimi soran sorular FARKLIDIR: "Balıkesir dışında"
  veya "başka şehirde" yurt içinde başka bir şehir demektir, "yurt dışında" değildir
  (örn. "Balıkesir dışında İME yapabilir miyim?" ile "İME yurt dışında yapılabilir mi?"
  FARKLIDIR; "uzaktan İME yapabilir miyim?" ile "İstanbul'da İME yapabilir miyim?" FARKLIDIR).
Yalnızca aynı olan adayların numaralarını virgülle yaz (örn. "2" veya "1,3").
Hiçbiri aynı değilse yalnızca "YOK" yaz."""


def find_same_questions(question: str, candidates: list[str]) -> list[int]:
    """Adaylardan yeni soruyla aynı olanların indekslerini tek çağrıda bulur."""
    if not candidates:
        return []
    numbered = "\n".join(f"{i}. {c}" for i, c in enumerate(candidates, start=1))
    verdict = complete(SAME_QUESTION_PROMPT, f"YENİ SORU: {question}\n\nADAY SORULAR:\n{numbered}")
    picked = {int(n) for n in re.findall(r"\d+", verdict)}
    return [i - 1 for i in sorted(picked) if 1 <= i <= len(candidates)]
