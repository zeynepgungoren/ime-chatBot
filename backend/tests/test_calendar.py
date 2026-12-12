"""Takvim parçalarından süreç çubuğu verisinin çıkarılması."""

from app.services.calendar_service import parse_calendar

HEADER = (
    "T.C. BALIKESİR ÜNİVERSİTESİ MÜHENDİSLİK FAKÜLTESİ 2026-2027 EĞİTİM-ÖĞRETİM YILI BAHAR "
    "YARIYILI İŞLETMEDE MESLEKİ EĞİTİM (İME) TAKVİMİ ( Güncelleme: 02.12.2026 ) "
    "İME Yapılacak Tarihler 08 Şubat - 09 Haziran 2027"
)
LINES = [
    "(Bahar Yarıyılı Ders Dönemi) İME Yapılacak İşletmenin Bölüm Onayına Sunulması için Son Tarih: 18 Aralık 2026",
    "İME Yapılacak İşletmenin Bölüm Tarafından Onay/Red için Son Tarih: 24 Aralık 2026",
    "İşyerinden İME Kabul Onayı Alma ve İME Başvuru Formunu Bölüme Teslim için Son Tarih: 15 Ocak 2027",
    "İME Başvurusu Kabul Olan Asil ve Yedek Öğrencilerin Bölüm Web Sayfasında İlanı: 20 Ocak 2027",
    "Asil ve Yedek Listelere İtiraz için Son Tarih: 22 Ocak 2027",
]


def chunks():
    # Gerçek takvim gibi: her tarih ayrı parça; kontenjan parçası tarih içermez
    return [f"{HEADER}\n{line}" for line in reversed(LINES)] + [f"{HEADER}\nBilgisayar kontenjanı: 40 kişi"]


def test_events_sorted_by_date():
    data = parse_calendar(chunks())
    assert [e["date"] for e in data["events"]] == [
        "2026-12-18", "2026-12-24", "2027-01-15", "2027-01-20", "2027-01-22",
    ]  # fmt: skip
    assert data["events"][0]["title"].startswith("İME Yapılacak İşletmenin")


def test_header_fields():
    data = parse_calendar(chunks())
    assert data["term"] == "Bahar"
    assert data["updated"] == "2026-12-02"
    assert (data["ime_start"], data["ime_end"]) == ("2027-02-08", "2027-06-09")


def test_phases_grouped_in_order():
    phases = parse_calendar(chunks())["phases"]
    assert [(p["key"], p["start"], p["end"]) for p in phases] == [
        ("isletme", "2026-12-18", "2026-12-24"),
        ("basvuru", "2027-01-15", "2027-01-15"),
        ("sonuc", "2027-01-20", "2027-01-22"),
        ("ime", "2027-02-08", "2027-06-09"),
    ]


def test_bad_dates_are_skipped():
    data = parse_calendar(["başlık\nSon tarih: 31 Şubat 2027\nToplantı: 3 Foo 2027"])
    assert data["events"] == [] and data["phases"] == []
