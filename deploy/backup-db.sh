#!/usr/bin/env bash
# Dumps the database, checks the dump is readable, and uploads it to S3.
# Runs every 30 minutes (salespilot-backup.timer) and before each deploy.
# Usage: backup-db.sh [frequent|predeploy]
set -Eeuo pipefail

KIND="${1:-frequent}"
# shellcheck disable=SC1091
source /etc/salespilot/server.env
export AWS_DEFAULT_REGION="$AWS_REGION"

exec 8>/run/salespilot-backup.lock
flock -w 1200 8 || { echo "Another backup is still running"; exit 1; }

DIR=/data/backups
mkdir -p "$DIR"; chmod 700 "$DIR"
NOW="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="$DIR/salespilot-$NOW-$KIND.dump"
trap 'rm -f "$FILE.part"' EXIT

docker exec salespilot-postgres pg_dump -U salespilot -d salespilot -Fc > "$FILE.part"
docker exec -i salespilot-postgres pg_restore --list < "$FILE.part" > /dev/null
mv "$FILE.part" "$FILE"

aws s3 cp --only-show-errors --sse AES256 "$FILE" \
  "s3://$OPS_BUCKET/db/$KIND/$(date -u +%Y/%m/%d)/$(basename "$FILE")"

# The first backup of each UTC day is also kept long-term.
TODAY="$(date -u +%F)"
if [ "$KIND" = frequent ] && [ "$(cat "$DIR/.last-daily" 2>/dev/null || true)" != "$TODAY" ]; then
  aws s3 cp --only-show-errors --sse AES256 "$FILE" "s3://$OPS_BUCKET/db/daily/salespilot-$TODAY.dump"
  echo "$TODAY" > "$DIR/.last-daily"
fi

# Keep the last 6 dumps on the server; S3 holds the history.
find "$DIR" -name 'salespilot-*.dump' -printf '%T@ %p\n' | sort -rn | tail -n +7 | cut -d' ' -f2- | xargs -r rm -f

# The CloudWatch alarm fires when this stops arriving, whatever the cause.
if [ "$KIND" = frequent ]; then
  aws cloudwatch put-metric-data --namespace SalesPilot --metric-name BackupSuccess --value 1
fi
USED="$(df --output=pcent /data | tail -1 | tr -dc 0-9)"
aws cloudwatch put-metric-data --namespace SalesPilot --metric-name DataDiskUsedPercent --value "$USED" --unit Percent
echo "Backup OK: $(basename "$FILE") ($(du -h "$FILE" | cut -f1))"
