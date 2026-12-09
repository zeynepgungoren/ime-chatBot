"""Yönerge parçalama testleri (ağ ve veritabanı gerektirmez)."""

from app.services.ingest.yonerge import chunk_yonerge_text

FILLER = "Bu bent uzunluk eşiğini aşmak için yazılmış açıklama metnidir. " * 4

# Gerçek yönergenin yapısını taklit eden metin: başlık satırı maddeden önce,
# Madde 11'de iki fıkra ve ikisinde de c) bendi var.
YONERGE_TEXT = f"""T.C.
BALIKESİR ÜNİVERSİTESİ
BİRİNCİ BÖLÜM
Amaç
MADDE 1- Bu Yönergenin amacı İME esaslarını düzenlemektir.

Eğitici Personelin Görev ve Yetkileri:
Madde 10- Eğitici personel öğrencileri denetler.

ÜÇÜNCÜ BÖLÜM
İşletmede Mesleki Eğitim
Madde 11- (1) İME esasları aşağıdaki gibidir.
a) İME 8. yarıyılda uygulanır. {FILLER}
b) İME bahar yarıyılında uygulanır. {FILLER}
c) BİMEK kabul edilecek öğrenci sayısını Dekanlığa bildirir. {FILLER}
k) Devamsızlık yedi (7) işgününü geçemez. {FILLER}

(2) İME uygulamasına başvuracak öğrenciler için aranan şartlar şunlardır:
a) Altıncı dönem sonu itibarıyla tüm dersleri tamamlamış olmak.
c) İME’ye başvuracak öğrencinin AGNO’su en düşük 2.5 olmalıdır.

DÖRDÜNCÜ BÖLÜM
Çeşitli ve Son Hükümler
Yürütme
Madde 16- (1) Bu Yönerge hükümlerini Rektör yürütür.
"""


def _by_label():
    chunks = chunk_yonerge_text(YONERGE_TEXT)
    labels = [c["article_no"] for c in chunks]
    assert len(labels) == len(set(labels)), f"tekrarlanan etiket: {labels}"
    return {c["article_no"]: c["content"] for c in chunks}


def test_article_labels_are_normalized():
    by_label = _by_label()
    assert "Madde 1" in by_label  # "MADDE 1" -> "Madde 1"
    assert "Madde 10" in by_label
    assert "Madde 16" in by_label


def test_same_bent_letter_in_different_fikra_gets_distinct_labels():
    by_label = _by_label()
    assert "BİMEK kabul edilecek" in by_label["Madde 11(1)-c"]
    assert "AGNO’su en düşük 2.5" in by_label["Madde 11(2)-c"]
    assert "Devamsızlık yedi (7)" in by_label["Madde 11(1)-k"]


def test_fikra_intro_is_added_as_context():
    by_label = _by_label()
    assert by_label["Madde 11(2)-c"].startswith(
        "İME Uygulama Yönergesi - Madde 11(2)-c "
        "(İME uygulamasına başvuracak öğrenciler için aranan şartlar şunlardır):"
    )


def test_titles_move_to_their_own_article():
    by_label = _by_label()
    # "Eğitici Personelin..." başlığı Madde 1'in sonunda değil Madde 10'da olmalı
    assert "Eğitici Personelin Görev" not in by_label["Madde 1"]
    assert "Eğitici Personelin Görev ve Yetkileri:" in by_label["Madde 10"]
    # Bölüm başlığı ve madde başlığı son bentte kalmamalı
    assert "DÖRDÜNCÜ BÖLÜM" not in by_label["Madde 11(2)-c"]
    assert "Yürütme" in by_label["Madde 16"]
