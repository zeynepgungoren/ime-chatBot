# Yayın imajı: derlenmiş arayüz + FastAPI (bkz. deploy/README.md)

FROM node:24-slim AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HOME=/cache/huggingface
WORKDIR /srv/backend
COPY backend/requirements.txt ./
# torch'un yalnızca işlemci sürümü: ekran kartı kitaplıkları birkaç GB yer kaplar
RUN pip install --no-cache-dir "$(grep '^torch==' requirements.txt)" --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/eval ./eval
COPY data /srv/data
COPY --from=web /src/backend/app/static/web ./app/static/web
RUN useradd --create-home ime && mkdir -p /cache/huggingface && chown -R ime /cache /srv/data
USER ime
EXPOSE 8000
# Tek süreç: soru sınırları ve gece görevi bellekte tutulur, model iki kez yüklenmesin.
# Vekil başlıklarına güvenilir, çünkü 8000 dışarı açılmaz; yalnızca Caddy ulaşabilir.
CMD ["sh", "-c", "python -m app.scripts.init_db && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
