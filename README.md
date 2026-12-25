# İME Asistanı

Balıkesir Üniversitesi Bilgisayar Mühendisliği öğrencilerinin **İşletmede Mesleki Eğitim (İME)** ile ilgili sorularını, bölümün resmî belgelerine dayanarak ve her cevapta kaynağını göstererek yanıtlayan web tabanlı soru-cevap asistanı.

- Öğrenci soruyu kendi kelimeleriyle sorar; sistem cevabı yalnızca İME Uygulama Yönergesi, İME takvimi, bölümün SSS belgesi ve bölüm duyurularından üretir ve dayandığı maddeyi gösterir (ör. *İME Uygulama Yönergesi, Madde 11(2)-c*).
- Belgelerde cevabı olmayan soruyu uydurmaz; öğrenci isterse soruyu **İME danışmanına iletir**. Danışmanın cevabı öğrenciye e-postayla gider ve Sıkça Sorulan Sorular (SSS) listesine eklenir.
- Belgeler her gece bölüm web sitesinden kontrol edilir; değişen belge kendiliğinden yeniden işlenir.
- Yönetici paneli (iki adımlı girişle korunur) üzerinden bekleyen sorular, geri bildirimler, soru kayıtları ve SSS yönetilir.

---

## İçindekiler

1. [Nasıl çalışır?](#nasıl-çalışır)
2. [Kullanılan teknolojiler](#kullanılan-teknolojiler)
3. [Klasör yapısı](#klasör-yapısı)
4. [Kurulum (geliştirme ortamı)](#kurulum-geliştirme-ortamı)
5. [Günlük kullanım](#günlük-kullanım)
6. [Ayarlar (.env)](#ayarlar-env)
7. [Bilgi tabanını güncelleme](#bilgi-tabanını-güncelleme)
8. [Gece görevi](#gece-görevi)
9. [Yönetici paneli](#yönetici-paneli)
10. [Testler](#testler)
11. [Güvenlik ve kişisel veriler](#güvenlik-ve-kişisel-veriler)
12. [Sık karşılaşılan sorunlar](#sık-karşılaşılan-sorunlar)

---

## Nasıl çalışır?

Sistem, **erişimle güçlendirilmiş üretim (RAG)** yöntemini kullanır: dil modeli kendi bilgisiyle değil, soruya en yakın belge parçalarıyla cevap verir.

```
Öğrencinin sorusu
   │
   ├─ 1. Kişisel veriler gizlenir (e-posta, telefon, öğrenci no, IBAN → [gizlendi])
   ├─ 2. Yayımlanmış bir SSS ile birebir aynıysa → SSS cevabı döner (dil modeli çağrılmaz)
   ├─ 3. Soru düzeltilir: yazım hataları, "peki bunu aşarsam?" gibi takip soruları,
   │     birden fazla soru (en fazla 3'e bölünür)
   ├─ 4. SSS ile anlamsal eşleşme varsa → SSS cevabı döner
   ├─ 5. Hibrit arama: vektör araması (bge-m3) + anahtar kelime araması (PostgreSQL)
   │     → Reciprocal Rank Fusion ile birleştirilir → en ilgili 8 parça
   ├─ 6. Bağlama komisyon cevapları, şablon ve belge bağlantıları eklenir
   ├─ 7. Dil modeli (Groq, gpt-oss-120b) kaynak etiketli parçalardan cevap üretir
   ├─ 8. Yalnızca cevapta gerçekten kullanılan kaynaklar gösterilir
   └─ 9. Soru kaydedilir; gece görevi kayıtlardan SSS listesini derler
         Cevap yoksa → "Danışmana ilet" seçeneği sunulur
```

Bilgi tabanındaki belgeler:

| Belge | Nereden gelir | Nasıl parçalanır |
| --- | --- | --- |
| İME Uygulama Yönergesi | Bölüm web sayfası (HTML) | Madde, fıkra ve bent düzeyinde |
| İME takvimi | Bölüm duyurularındaki takvim PDF'i | Her olay satırı ayrı parça; kontenjan tablosu ayrı |
| Bölüm SSS belgesi | İME sayfasındaki SSS PDF'i | Her soru-cevap çifti bir parça |
| Bölüm duyuruları | Elle eklenir (`data/raw/duyurular`) | Her soru-cevap çifti bir parça |
| Şablon ve formlar | Bölüm ve fakülte İME sayfaları | Parçalanmaz; bağlantı olarak saklanır ve kart olarak gösterilir |

---

## Kullanılan teknolojiler

| Katman | Teknoloji |
| --- | --- |
| Sunucu | Python 3.14, FastAPI, SQLAlchemy 2, Uvicorn |
| Veritabanı | PostgreSQL 17 + pgvector (Docker ile) |
| Metin vektörleri | `bge-m3` (sentence-transformers, yerel olarak çalışır, 1024 boyut) |
| Dil modeli | Groq API üzerinden `openai/gpt-oss-120b` |
| Belge işleme | PyMuPDF, BeautifulSoup |
| Arayüz | React 19, TypeScript, Vite, Tailwind CSS 4 |
| İki adımlı giriş | TOTP (RFC 6238), QR kod için `segno` |
| Test | pytest |

---

## Klasör yapısı

```
ime-chatBot/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI uygulaması, güvenlik başlıkları, arka plan görevleri
│   │   ├── api/routes/          # API uçları: chat, forward, feedback, calendar, admin, admin_auth, pages
│   │   ├── core/                # ayarlar (config), veritabanı, e-posta, istek sınırları
│   │   ├── models/              # veritabanı tabloları
│   │   ├── services/            # iş mantığı
│   │   │   ├── rag_service.py       # soru düzeltme, hibrit arama, cevap üretimi
│   │   │   ├── faq_service.py       # SSS eşleştirme ve derleme, kişisel veri gizleme
│   │   │   ├── forward_service.py   # danışmana iletme, bildirim, cevaplama
│   │   │   ├── nightly_service.py   # gece görevi
│   │   │   ├── retention_service.py # saklama süresi dolan kayıtların silinmesi
│   │   │   ├── admin_auth_service.py# yönetici hesapları, oturum, TOTP
│   │   │   └── ingest/              # belge toplama: yonerge, takvim, sss, duyuru
│   │   ├── scripts/             # komut satırı betikleri (init_db, create_admin, ingest...)
│   │   └── static/web/          # derlenmiş React arayüzü (npm run build üretir)
│   ├── eval/                    # değerlendirme soru seti (questions.yaml) ve çalıştırıcı
│   ├── tests/                   # birim ve entegrasyon testleri
│   └── requirements.txt
├── frontend/
│   ├── src/                     # öğrenci arayüzü (App.tsx, components/)
│   ├── src/admin/               # yönetici paneli
│   ├── index.html, admin.html   # iki giriş sayfası
│   └── vite.config.ts
├── data/raw/duyurular/          # elle eklenen duyuru PDF'leri
├── infra/postgres/init.sql      # pgvector eklentisini açar
├── docker-compose.dev.yml       # veritabanı (PostgreSQL + pgvector)
└── .env.example                 # ayar şablonu
```

---

## Kurulum (geliştirme ortamı)

### Gerekenler

- [Python 3.14](https://www.python.org/downloads/)
- [Node.js 24](https://nodejs.org/) (arayüzü derlemek için)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (veritabanı için)
- Bir [Groq API anahtarı](https://console.groq.com/keys) (ücretsiz katman yeterli)
- Yaklaşık 5 GB boş disk (bge-m3 modeli ilk çalıştırmada yaklaşık 2,3 GB indirilir)

Aşağıdaki komutlar Windows PowerShell içindir; macOS/Linux farkları ayrıca belirtilmiştir.

### 1. Depoyu indirin

```powershell
git clone https://github.com/zeynepgungoren/ime-chatBot.git
cd ime-chatBot
```

### 2. Ayar dosyasını oluşturun

```powershell
Copy-Item .env.example .env
```

`.env` dosyasını açıp en az şunları doldurun:

- `POSTGRES_PASSWORD`: kendi belirlediğiniz bir şifre
- `GROQ_API_KEY`: Groq anahtarınız
- `SECRET_KEY`: şu komutun çıktısı: `python -c "import secrets;print(secrets.token_urlsafe(32))"`

> `.env` git'e eklenmez. İçindeki şifre ve anahtarları kimseyle paylaşmayın, commit etmeyin.

### 3. Veritabanını başlatın

```powershell
docker compose -f docker-compose.dev.yml --env-file .env up -d
```

`docker ps` komutunda `ime-db` kapsayıcısı `healthy` görünmelidir.

### 4. Python ortamını kurun

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

### 5. Tabloları oluşturun ve belgeleri yükleyin

`backend` klasöründe, sanal ortam açıkken:

```powershell
python -m app.scripts.init_db                   # tablolar
python -m app.scripts.ingest                    # İME Uygulama Yönergesi
python -m app.scripts.ingest_takvim_templates   # takvim ve şablon bağlantıları
python -m app.scripts.ingest_sss                # bölüm SSS belgesi
python -m app.scripts.ingest_duyuru ..\data\raw\duyurular\2026-06-13_poster_final_dosyasi_sss.pdf --tarih 2026-06-13
```

İlk komutlardan biri bge-m3 modelini indirir; bu birkaç dakika sürebilir.

### 6. İlk yöneticiyi oluşturun

```powershell
python -m app.scripts.create_admin --email ad.soyad@balikesir.edu.tr --name "Ad Soyad"
```

Şifre ekranda görünmeden iki kez sorulur (en az 10 karakter). Diğer yöneticiler daha sonra panelden davet edilir.

### 7. Arayüzü derleyin

```powershell
cd ..\frontend
npm install
npm run build
```

Derlenen dosyalar `backend/app/static/web/` klasörüne yazılır ve FastAPI tarafından sunulur.

### 8. Sunucuyu başlatın

```powershell
cd ..\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- Öğrenci arayüzü: http://127.0.0.1:8000/
- Yönetici paneli: http://127.0.0.1:8000/admin
- API belgeleri (yalnızca geliştirmede): http://127.0.0.1:8000/docs

Yönetici paneline ilk girişte doğrulama uygulaması (Google Authenticator, Microsoft Authenticator vb.) kurulumu istenir.

---

## Günlük kullanım

Kurulum bir kez yapıldıktan sonra her seferinde:

```powershell
docker start ime-db                         # veritabanı
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Arayüz üzerinde çalışırken** her değişiklikte yeniden derlemek yerine Vite geliştirme sunucusunu kullanın (FastAPI de açık olmalı):

```powershell
cd frontend
npm run dev
```

Vite, sayfayı http://localhost:5173/static/web/ adresinde açar ve API isteklerini 8000 portundaki FastAPI'ye yönlendirir. Değişiklikler sayfayı yenilemeden görünür. İş bitince `npm run build` ile derlemeyi güncelleyin.

---

## Ayarlar (.env)

Tüm ayarların açıklaması [.env.example](.env.example) içindedir. Önemli olanlar:

| Ayar | Varsayılan | Açıklama |
| --- | --- | --- |
| `GROQ_API_KEY` | – | Dil modeli anahtarı (zorunlu) |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Kullanılan model |
| `SECRET_KEY` | rastgele | Soru iletme bağlantılarının imzası; boşsa her açılışta değişir |
| `NIGHTLY_JOB_HOUR` | `3` | Gece görevinin saati |
| `NIGHTLY_JOBS_ENABLED` | `true` | Gece görevini aç/kapat |
| `RATE_LIMIT_PER_MINUTE` / `_PER_DAY` | `6` / `60` | IP başına soru sınırı |
| `REQUIRE_ADMIN_2FA` | `true` | Yöneticilere iki adımlı giriş zorunlu |
| `QUESTION_RETENTION_DAYS` | `365` | Soru kayıtlarının saklama süresi |
| `SMTP_*` | boş | E-posta ayarları; boşsa e-posta gönderilmez |
| `ALERT_EMAIL_TO` | boş | Danışmanın e-postası (yeni soru ve hata bildirimleri) |
| `ADVISOR_NOTIFY_START_HOUR` / `_END_HOUR` | `8` / `17` | Danışmana bildirim gönderilen saat aralığı |

E-posta ayarlanmazsa sistem çalışmaya devam eder; yalnızca bildirimler gönderilmez ve öğrenciye cevap e-postası gitmez.

---

## Bilgi tabanını güncelleme

Yönerge, takvim, şablonlar ve bölüm SSS belgesi **gece görevi tarafından kendiliğinden** güncellenir. Elle güncellemek için (`backend` klasöründen):

| Komut | Ne yapar |
| --- | --- |
| `python -m app.scripts.ingest` | Yönergeyi siteden günceller |
| `python -m app.scripts.ingest_takvim_templates` | Takvimi ve şablon bağlantılarını günceller |
| `python -m app.scripts.ingest_sss` | Bölüm SSS belgesini günceller |
| `python -m app.scripts.ingest_duyuru <pdf> --tarih YYYY-AA-GG [--url <adres>]` | Soru-cevap biçimindeki bir duyuruyu ekler |
| `python -m app.scripts.build_faq` | SSS listesini soru kayıtlarından yeniden derler |

- Belge değişmemişse (SHA-256 özeti aynıysa) yeniden işlenmez. Ayrıştırma kodu değiştiğinde zorla yeniden işlemek için komutun sonuna `--force` ekleyin.
- Belge değiştiğinde eski sürüm silinmez, pasif yapılır; bot yalnızca aktif sürümü kullanır.
- 90 günden eski duyurulardan gelen bilgilere cevapta "güncelliğini kontrol edin" notu eklenir.

---

## Gece görevi

Sunucu açıkken her gece `NIGHTLY_JOB_HOUR` saatinde (varsayılan 03:00) şu adımlar sırayla çalışır:

1. **saklama_suresi**: süresi dolan soru kayıtları, geri bildirimler, e-posta adresleri ve işlem kayıtları silinir
2. **yonerge**: yönerge siteden kontrol edilir
3. **takvim_ve_sablonlar**: yeni takvim ve şablon bağlantıları kontrol edilir
4. **bolum_sss**: bölüm SSS belgesi kontrol edilir
5. **sss**: öğrenci soruları kümelenir, yeni SSS başlıkları oluşturulur (yönetici onayı bekler), eski cevaplar yenilenir

Sonuçlar yönetici panelinin **Gece görevi** sayfasında görünür; buradan görev elle de başlatılabilir. Komut satırından:

```powershell
python -m app.scripts.nightly
```

> Gece görevi sunucu içinde çalışır. Sunucu o saatte kapalıysa görev çalışmaz.
> Groq'un ücretsiz katmanında günlük 100 istek sınırı vardır; kota dolarsa **sss** adımı hata verir ve ertesi gün tekrar dener.

---

## Yönetici paneli

`/admin` adresinden e-posta, şifre ve doğrulama uygulamasındaki 6 haneli kodla girilir.

| Sayfa | İşlev |
| --- | --- |
| Özet | Yapılacak işler, toplam soru, cevaplanma oranı, son 14 günün grafiği |
| Cevap bekleyen sorular | Danışmana iletilen sorular: SSS'ye ekleyerek cevapla, yalnızca e-postayla cevapla veya kapat |
| Geri bildirimler | Öğrencilerin "hatalı" olarak işaretlediği cevaplar |
| Soru-cevap kayıtları | Tüm sorular, arama ve süzme; SSS başlıklarını onaylama ve düzenleme |
| Gece görevi | Son çalıştırmaların sonuçları, elle başlatma |
| Yöneticiler ve hesap | Yönetici davet etme, şifre ve doğrulama ayarları, işlem geçmişi |

**Telefonunu kaybeden yönetici:** Kurulumda verilen 10 yedek koddan biriyle girebilir. Yedek kodlar da yoksa başka bir yönetici panelden doğrulamayı sıfırlar; tek yönetici varsa sunucuda:

```powershell
python -m app.scripts.create_admin --email ad.soyad@balikesir.edu.tr --disable-2fa
```

---

## Testler

### Birim ve entegrasyon testleri

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```

Testler dil modeli ve web siteleri yerine sahte nesneler kullanır; Groq kotası harcamaz.

### Arayüz denetimi

```powershell
cd frontend
npx tsc -b        # TypeScript tür denetimi
npm run lint      # oxlint
```

### Cevap kalitesi değerlendirmesi

`backend/eval/questions.yaml` içinde beklenen içerik ve kaynaklarıyla birlikte 80 test sorusu vardır. Bu set **gerçek veritabanını ve Groq'u kullanır**, bu yüzden kota harcar:

```powershell
python -m eval.run_eval                     # bütün sorular
python -m eval.run_eval yonerge-agno        # yalnızca belirtilen soru
python -m eval.run_eval --prefix sss-pdf-   # bu önekle başlayan sorular
python -m eval.run_eval --verbose           # geçen soruların cevaplarını da yaz
python -m eval.run_eval --wait-daily        # günlük kota dolarsa açılmasını bekle
```

Test soruları soru kayıtlarına ve SSS'ye girmez. Bir soru gerçekten sorulan her cevap yaklaşık 2–3 Groq isteği harcadığı için tüm seti tek günde çalıştırmak ücretsiz kotayı aşar; konulara göre parça parça çalıştırın.

---

## Güvenlik ve kişisel veriler

- **Kişisel veri gizleme:** Öğrencinin yazdığı e-posta, cep telefonu, IBAN ve 7+ haneli numaralar (öğrenci no, T.C. kimlik no) dil modeline gönderilmeden ve veritabanına yazılmadan önce `[gizlendi]` ile değiştirilir. İsimler tanınmaz.
- **Saklama süreleri:** Soru kayıtları ve geri bildirimler 365 gün, yönetici işlem kayıtları 730 gün saklanır. Öğrencinin bıraktığı e-posta cevap gönderilince silinir.
- **Yönetici girişi:** Kişisel hesaplar, scrypt ile özetlenmiş şifreler, zorunlu iki adımlı doğrulama, 8 saatlik HttpOnly/SameSite=Strict oturum çerezi, hatalı giriş sınırı (hesap başına 15 dakikada 5).
- **İstek sınırları:** Soru sorma dakikada 6 / günde 60, danışmana iletme saatte 5 / günde 10.
- **Güvenlik başlıkları:** CSP, X-Frame-Options, nosniff, Referrer-Policy, HTTPS'te HSTS; izin verilen alan adları dışındaki istekler reddedilir.
- **İşlem geçmişi:** Yöneticilerin yaptığı işlemler kimin ne zaman yaptığıyla kaydedilir.

---

## Sık karşılaşılan sorunlar

| Sorun | Çözüm |
| --- | --- |
| `connection refused` / veritabanına bağlanamıyor | `docker start ime-db` ile veritabanını başlatın; Docker Desktop'ın açık olduğundan emin olun |
| 5432 portu dolu | Bilgisayarda başka bir PostgreSQL çalışıyor; `.env` içinde `POSTGRES_PORT` değerini değiştirin (ör. 5433) |
| `/admin` "Yönetici paneli derlenmemiş" diyor | `frontend` klasöründe `npm run build` çalıştırın |
| Bot "Asistan şu anda yoğun" / "yanıt veremiyor" diyor | Groq kotası dolmuş olabilir (günlük 100 istek); ertesi gün açılır. Bu sırada yayımlanmış bir SSS ile birebir aynı sorular yine cevaplanır, diğerlerinde benzer SSS başlıkları önerilir |
| İlk soru çok yavaş | bge-m3 modeli ilk kullanımda belleğe yüklenir; sonraki sorular hızlıdır |
| Gece görevi çalışmamış | Sunucu görev saatinde açık olmalıdır; panelden elle başlatabilirsiniz |
| Doğrulama kodu kabul edilmiyor | Telefonun saatinin otomatik ayarlı olduğundan emin olun; aynı kod ikinci kez kullanılamaz |
| "İlet" düğmesi geçersiz bağlantı diyor | `.env` içinde `SECRET_KEY` boşsa sunucu yeniden başlayınca eski sayfalardaki bağlantılar geçersizleşir; sabit bir değer verin |

---

## Ekip

Balıkesir Üniversitesi Mühendislik Fakültesi, Bilgisayar Mühendisliği Bölümü, Bitirme Projesi (2026–2027).
