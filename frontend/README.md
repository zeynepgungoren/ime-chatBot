# İME Asistanı – öğrenci arayüzü (React)

Vite + React + TypeScript + Tailwind CSS. Derlenen dosyaları FastAPI sunar.

## Geliştirme

```bash
npm install
npm run dev        # http://localhost:5173/static/web/  (API istekleri :8000'deki FastAPI'ye gider)
```

Backend ayrıca çalışıyor olmalı (`uvicorn app.main:app --reload`, backend/ içinde).

## Derleme

```bash
npm run build      # çıktı: backend/app/static/web/  (git'e eklenmez)
```

Derleme varsa `/` adresi bu arayüzü açar; yoksa eski arayüz (`backend/app/static/index.html`) açılır.

## Yapı

- `src/components/` – Header, Chat (sohbet, danışmana iletme, cevap geri bildirimi), Sidebar (SSS, şablonlar), A11yPanel (erişilebilirlik)
- `src/utils/api.ts` – backend uç noktaları ve tipleri
- `src/utils/settings.tsx` – erişilebilirlik/tema ayarları (tarayıcıda saklanır)
- `src/index.css` – renk değişkenleri (açık, koyu, yüksek kontrast)

Sayfada PDF bağlantısı gösterilmez (`isShownTemplate`); yalnızca doldurulacak şablonlar ve web bağlantıları.
