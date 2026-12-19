#!/usr/bin/env bash
# Veritabanını yedekler, 14 günden eski yedekleri siler.
#   ./deploy/backup.sh            (cron ile her gece çalışır, bkz. deploy/README.md)
# Yedeklerde öğrenci verisi bulunur: dosyalar yalnızca sahibine açıktır.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
dir="${BACKUP_DIR:-$HOME/ime-backups}"
keep_days="${KEEP_DAYS:-14}"
mkdir -p "$dir"
file="$dir/ime-$(date +%Y%m%d-%H%M%S).dump"
trap 'rm -f "$file.part"' EXIT
docker compose -f docker-compose.prod.yml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' </dev/null >"$file.part"
# Yarım kalan ya da bozuk bir dosya yedek sayılmasın
docker compose -f docker-compose.prod.yml exec -T db pg_restore --list <"$file.part" >/dev/null
mv "$file.part" "$file"
find "$dir" -name 'ime-*.dump' -mtime +"$keep_days" -delete
echo "Yedek alındı: $file ($(du -h "$file" | cut -f1))"
