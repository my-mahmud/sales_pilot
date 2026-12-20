#!/usr/bin/env bash
# Dumps the database and the uploads volume. Usage: home-backup.sh [daily|predeploy]
# See docs/self-hosting-cloudflare-tunnel.md, section 9.
set -Eeuo pipefail
KIND="${1:-daily}"
DIR="${BACKUP_DIR:-$HOME/salesvector-backups}"
NOW="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$DIR"; chmod 700 "$DIR"

FILE="$DIR/db-$NOW-$KIND.dump"
trap 'rm -f "$FILE.part"' EXIT
docker exec salesvector-postgres pg_dump -U salespilot -d salespilot -Fc > "$FILE.part"
docker exec -i salesvector-postgres pg_restore --list < "$FILE.part" > /dev/null   # dump is readable
mv "$FILE.part" "$FILE"

docker run --rm -v salesvector_uploads:/u:ro -v "$DIR":/b alpine \
  tar czf "/b/uploads-$NOW-$KIND.tgz" -C /u .

# Keep 14 days locally.
find "$DIR" -name 'db-*.dump' -mtime +14 -delete
find "$DIR" -name 'uploads-*.tgz' -mtime +14 -delete

# Off-site copy (strongly recommended, see the guide):
# rclone copy "$DIR" r2:salesvector-backups --max-age 25h
echo "Backup done: $FILE"
