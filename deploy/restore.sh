#!/usr/bin/env bash
# Yedeği geri yükler. DİKKAT: sunucudaki mevcut verinin yerine yedektekini koyar.
#   ./deploy/restore.sh ~/ime-backups/ime-20270101-030000.dump
set -euo pipefail
file="$(realpath "${1:?Kullanım: ./deploy/restore.sh <yedek dosyası>}")"
cd "$(dirname "$0")/.."
dc() { docker compose -f docker-compose.prod.yml "$@"; }
dc up -d --wait db
dc exec -T db pg_restore --list <"$file" >/dev/null || { echo "Bu dosya geçerli bir yedek değil."; exit 1; }
read -rp "Sunucudaki mevcut veritabanı silinip bu yedek yüklenecek. Devam için 'evet' yazın: " answer
[ "$answer" = evet ] || { echo "Vazgeçildi."; exit 1; }
dc stop app
# Tek işlem: yükleme yarıda kalırsa eski veri olduğu gibi kalır
dc exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --single-transaction' <"$file"
echo "Yüklendi. Uygulamayı başlatmak için: docker compose -f docker-compose.prod.yml up -d"
