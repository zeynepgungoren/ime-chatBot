"""API istek gövdeleri (doğrulama kuralları burada)."""

from typing import Literal

from pydantic import BaseModel, Field

MAX_QUESTION_CHARS = 500
MAX_ANSWER_CHARS = 4000


# ------------------------------------------------------------------ öğrenci


class HistoryTurn(BaseModel):
    question: str = Field(max_length=MAX_QUESTION_CHARS)
    answer: str = Field(max_length=MAX_ANSWER_CHARS)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    # Takip soruları için son soru-cevaplar (eskiden yeniye); arayüz son 3'ü gönderir
    history: list[HistoryTurn] = Field(default_factory=list, max_length=5)


class ForwardRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    token: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=254)  # isteğe bağlı


MAX_FEEDBACK_CHARS = 1000


class FeedbackRequest(BaseModel):
    # iyi/kotu: bir cevaba verilen oy; genel: asistan hakkında serbest geri bildirim
    rating: Literal["iyi", "kotu", "genel"]
    reason: Literal["yanlis", "eksik", "guncel_degil", "anlasilmadi"] | None = None
    comment: str | None = Field(default=None, max_length=MAX_FEEDBACK_CHARS)
    question: str | None = Field(default=None, max_length=MAX_QUESTION_CHARS)
    answer: str | None = Field(default=None, max_length=MAX_ANSWER_CHARS)


# ------------------------------------------------------------------ yönetici


class FaqUpdate(BaseModel):
    is_approved: bool | None = None
    # Yöneticinin cevabı; verilirse botun cevabının yerine geçer
    answer: str | None = Field(default=None, min_length=1, max_length=MAX_ANSWER_CHARS)
    # SSS'de görünen soru metni; öğrencinin soru kaydı değişmez
    question: str | None = Field(default=None, min_length=1, max_length=MAX_QUESTION_CHARS)


class ForwardAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)
    # sss: SSS'de yayımla (öğrenci e-posta bıraktıysa ona da bildir);
    # eposta: kişisel cevap, yalnızca öğrencinin e-postasına gider
    channel: Literal["sss", "eposta"] = "sss"
    # SSS'de gösterilecek soru metni (yalnızca sss için; kişisel ayrıntılar çıkarılabilir)
    question: str = Field(default="", max_length=MAX_QUESTION_CHARS)
