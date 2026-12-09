"""Türkçe metin yardımcıları."""


def tr_lower(text: str) -> str:
    """Türkçe küçük harf. str.lower() "İ"yi "i̇" (i + birleşik nokta) yaptığı için
    "İşbirliği" -> "işbirliği" eşleşmesi bozuluyordu; İ/I önce elle çevrilir."""
    return text.replace("İ", "i").replace("I", "ı").lower()
