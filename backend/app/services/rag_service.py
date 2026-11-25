import os
from functools import lru_cache

from app.models.document import Document, DocumentChunk, Template
from groq import Groq
from sentence_transformers import SentenceTransformer
from sqlalchemy.orm import Session

SYSTEM_PROMPT = """Sen Balıkesir Üniversitesi Bilgisayar Mühendisliği Bölümü İşletmede Mesleki Eğitim (İME) Resmi Asistanısın.
Görevin, öğrencilerin İME ile ilgili sorularını YALNIZCA aşağıda sana verilen resmi bağlam (yönerge ve takvim) metinlerine dayanarak yanıtlamaktır.

KESİN KURALLAR:
1. SIFIR HALÜSİNASYON: Bağlamda yer almayan hiçbir bilgiyi uydurma, tahmin yürütme veya genel staj kurallarıyla karıştırma.
2. KAYNAK GÖSTERİMİ: Cevabının içinde mutlaka dayandığın madde numarasını veya belge adını belirt (Örn: "İME Uygulama Yönergesi Madde 11(a) uyarınca...").
3. KAPSAM DIŞI / BELİRSİZ DURUMLAR: Sorunun cevabı verilen bağlamda yoksa veya özel mazeret/istisna içeriyorsa kesinlikle yorum yapma; "Bu konuda İME yönergesinde açık bir hüküm bulunmamaktadır. Detaylı bilgi ve değerlendirme için Bilgisayar Mühendisliği İME Komisyonu ile iletişime geçmelisiniz." diyerek yönlendir.
4. DİL VE ÜSLUP: Net, resmi, anlaşılır ve öğrenciye yol gösterici Türkçe kullan."""


@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    return SentenceTransformer("BAAI/bge-m3")


def retrieve_relevant_chunks(
    db: Session, query: str, top_k: int = 5
) -> list[DocumentChunk]:
    model = get_embedding_model()
    query_vec = model.encode(query, normalize_embeddings=True).tolist()

    results = (
        db.query(DocumentChunk)
        .join(Document, DocumentChunk.document_id == Document.id)
        .filter(Document.is_active.is_(True))
        .order_by(DocumentChunk.embedding.cosine_distance(query_vec))
        .limit(top_k)
        .all()
    )
    return results


def find_matching_templates(db: Session, query: str) -> list[dict]:
    query_lower = query.lower()
    templates = db.query(Template).all()
    matched = []

    for tpl in templates:
        keywords = [
            k.strip().lower() for k in (tpl.keywords or "").split(",") if k.strip()
        ]
        if any(kw in query_lower for kw in keywords):
            matched.append(
                {
                    "id": tpl.id,
                    "name": tpl.name,
                    "file_path": tpl.file_path,
                    "file_format": tpl.file_format,
                }
            )
    return matched


def generate_chat_response(db: Session, question: str) -> dict:
    chunks = retrieve_relevant_chunks(db, question, top_k=5)
    matched_templates = find_matching_templates(db, question)

    if not chunks:
        return {
            "answer": "Bilgi tabanında aktif bir İME dokümanı bulunamadı. Lütfen İME Komisyonu ile iletişime geçin.",
            "sources": [],
            "templates": matched_templates,
        }

    context_blocks = []
    sources = []
    for ch in chunks:
        context_blocks.append(str(ch.content))
        art_no = str(ch.article_no) if ch.article_no is not None else ""
        if art_no and art_no not in sources:
            sources.append(art_no)

    context_text = "\n\n---\n\n".join(context_blocks)

    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    model_name = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

    completion = client.chat.completions.create(
        model=model_name,
        temperature=0.1,  # Halüsinasyonu önlemek için düşük sıcaklık
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"RESMİ İME BAĞLAM METİNLERİ:\n{context_text}\n\nÖĞRENCİ SORUSU:\n{question}",
            },
        ],
    )

    answer_text = completion.choices[0].message.content or ""

    return {
        "answer": answer_text,
        "sources": sources,
        "templates": matched_templates,
    }
