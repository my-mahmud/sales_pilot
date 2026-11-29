#!/usr/bin/env bash
# Restores the database from S3. Run on the server as root.
#   restore-db.sh list                 recent backups
#   restore-db.sh test    latest|KEY   restore into a scratch database, then drop it
#   restore-db.sh restore latest|KEY   replace the live database (the old one is kept)
set -Eeuo pipefail

# shellcheck disable=SC1091
source /etc/salespilot/server.env
export AWS_DEFAULT_REGION="$AWS_REGION"
BASE=/opt/salespilot
MODE="${1:-}"; KEY="${2:-}"

sql() { docker exec salespilot-postgres psql -v ON_ERROR_STOP=1 -U salespilot -d "$1" -Atqc "$2"; }
# JSON, not text output: with text the CLI sorts each 1000-key page separately.
keys() {
  aws s3api list-objects-v2 --bucket "$OPS_BUCKET" --prefix db/ --output json \
    | jq -r '.Contents | sort_by(.LastModified)[].Key'
}

case "$MODE" in
  list) keys | tail -60; exit 0 ;;
  test|restore) [ -n "$KEY" ] || { echo "Give a backup key, or 'latest'"; exit 1; } ;;
  *) sed -n '2,5p' "$0"; exit 1 ;;
esac
if [ "$KEY" = latest ]; then KEY="$(keys | tail -1)"; fi

STAMP="$(date -u +%Y%m%d%H%M%S)"
NEW="salespilot_restore_$STAMP"
OLD="salespilot_before_$STAMP"
FILE="$(mktemp /data/restore.XXXXXX)"
DROP_NEW=1
cleanup() {
  rm -f "$FILE"
  if [ "$DROP_NEW" = 1 ]; then sql postgres "DROP DATABASE IF EXISTS $NEW" || true; fi
}
trap cleanup EXIT

echo "==> Downloading $KEY"
aws s3 cp --only-show-errors "s3://$OPS_BUCKET/$KEY" "$FILE"
echo "==> Restoring into $NEW"
sql postgres "CREATE DATABASE $NEW"
docker exec -i salespilot-postgres pg_restore -U salespilot -d "$NEW" --no-owner --exit-on-error < "$FILE"
echo "    tables:        $(sql "$NEW" "SELECT count(*) FROM pg_tables WHERE schemaname='public'")"
echo "    organizations: $(sql "$NEW" "SELECT count(*) FROM organizations")"
echo "    users:         $(sql "$NEW" "SELECT count(*) FROM users")"

if [ "$MODE" = test ]; then echo "==> Restore test PASSED"; exit 0; fi

echo
echo "This replaces the LIVE database with $KEY."
echo "Anything written since that backup leaves the live site (it is kept in $OLD)."
read -r -p "Type RESTORE to continue: " answer
[ "$answer" = RESTORE ] || { echo "Cancelled"; exit 1; }

# Same lock as deploy.sh, so a merge cannot restart the app half way through.
exec 9>/run/salespilot-deploy.lock
flock -w 900 9 || { echo "A deploy is running; try again"; exit 1; }

TAG="$(cat "$BASE/current-tag")"
export ECR_REGISTRY IMAGE_TAG="$TAG"
compose() {
  docker compose --env-file "$BASE/.env.production" --project-directory "$BASE/releases/$TAG" \
    -f "$BASE/releases/$TAG/docker-compose.prod.yml" "$@"
}

trap 'cleanup; compose up -d api worker beat || true' EXIT
compose stop api worker beat
sql postgres "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('salespilot','$NEW') AND pid<>pg_backend_pid()" >/dev/null
sql postgres "ALTER DATABASE salespilot RENAME TO $OLD"
if ! sql postgres "ALTER DATABASE $NEW RENAME TO salespilot"; then
  sql postgres "ALTER DATABASE $OLD RENAME TO salespilot"
  echo "Swap failed; the original database is back in place"; exit 1
fi
DROP_NEW=0
# An older backup may predate the running code's schema.
compose run --rm --no-deps -T api alembic upgrade head
echo "==> Restored. The previous data is in $OLD; once you are sure, remove it with:"
echo "    docker exec salespilot-postgres dropdb -U salespilot $OLD"
