#!/usr/bin/env bash
# Runs on the server as root, started by .github/workflows/deploy.yml via SSM.
# Usage: deploy.sh <12-char image tag>
set -Eeuo pipefail

TAG="${1:?usage: deploy.sh <image tag>}"
BASE=/opt/salespilot
RELEASE="$BASE/releases/$TAG"
# AWS_REGION, ECR_REGISTRY, OPS_BUCKET, SECRET_ID (docs/aws-ec2-deployment.md, 3.3)
# shellcheck disable=SC1091
source /etc/salespilot/server.env
export AWS_DEFAULT_REGION="$AWS_REGION" ECR_REGISTRY

exec 9>/run/salespilot-deploy.lock
flock -w 900 9 || { echo "Another deploy is still running"; exit 1; }

mountpoint -q /data || { echo "/data is not mounted; refusing to start an empty database"; exit 1; }

echo "==> Fetching settings from Secrets Manager"
umask 077
trap 'rm -f "$BASE/.env.production.new"' EXIT
aws secretsmanager get-secret-value --secret-id "$SECRET_ID" --query SecretString --output text \
  | bash "$RELEASE/deploy/render-env.sh" > "$BASE/.env.production.new"
mv "$BASE/.env.production.new" "$BASE/.env.production"
umask 022

compose() { # compose <tag> <args...>
  local tag="$1"; shift
  IMAGE_TAG="$tag" docker compose --env-file "$BASE/.env.production" \
    --project-directory "$BASE/releases/$tag" -f "$BASE/releases/$tag/docker-compose.prod.yml" "$@"
}

echo "==> Pulling images for $TAG"
aws ecr get-login-password | docker login --username AWS --password-stdin "$ECR_REGISTRY" >/dev/null
compose "$TAG" pull --quiet

echo "==> Starting Postgres and Redis"
mkdir -p /data/postgres /data/redis
compose "$TAG" up -d --wait --wait-timeout 180 postgres redis

echo "==> Backing up before migrating"
chmod +x "$RELEASE"/deploy/*.sh
"$RELEASE/deploy/backup-db.sh" predeploy

echo "==> Running migrations"
# Nothing has been switched yet, so a failure here leaves the old version serving.
compose "$TAG" run --rm --no-deps -T api alembic upgrade head
# The LangGraph tables must be created by one process on its own: on a new database
# api, worker and beat otherwise deadlock on CREATE INDEX CONCURRENTLY at startup.
compose "$TAG" run --rm --no-deps -T api python -c   "import asyncio; from app.agents.base import bootstrap_checkpoint_tables as b; asyncio.run(b())"

PREVIOUS="$(cat "$BASE/current-tag" 2>/dev/null || true)"

restarts() {
  local svc id
  for svc in worker beat caddy alloy; do
    id="$(compose "$TAG" ps -q "$svc")"
    [ -n "$id" ] || { echo "$svc missing"; continue; }
    echo "$svc $(docker inspect -f '{{.State.Status}} {{.RestartCount}}' "$id")"
  done
}

healthy() {
  local before after
  compose "$TAG" up -d --wait --wait-timeout 240 --remove-orphans || return 1
  # These have no healthcheck, so check that they stay up.
  before="$(restarts)"; sleep 25; after="$(restarts)"
  if [ "$before" != "$after" ] || [ "$(grep -c ' running ' <<<"$after")" != 4 ]; then
    echo "Not stable: $after"; return 1
  fi
}

echo "==> Switching to $TAG"
if ! healthy; then
  echo "!! $TAG is unhealthy. Recent logs:"
  compose "$TAG" ps -a || true
  compose "$TAG" logs --tail 40 api worker beat web caddy || true
  if [ -n "$PREVIOUS" ] && [ "$PREVIOUS" != "$TAG" ] && [ -d "$BASE/releases/$PREVIOUS" ]; then
    echo "!! Rolling back to $PREVIOUS (migrations are not reverted)"
    compose "$PREVIOUS" up -d --wait --wait-timeout 240 --remove-orphans
  fi
  exit 1
fi

echo "$TAG" > "$BASE/current-tag"
ln -sfn "$RELEASE" "$BASE/current"

echo "==> Installing the backup timer"
install -m 644 "$RELEASE"/deploy/systemd/* /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now salespilot-backup.timer

echo "==> Cleaning up"
docker image prune -af --filter until=168h >/dev/null || true
# Keep the 5 newest releases and, always, the current and previous ones.
while IFS= read -r old; do
  case "$old" in "$TAG"|"$PREVIOUS") ;; *) rm -rf "${BASE:?}/releases/${old:?}" ;; esac
done < <(find "$BASE/releases" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %f\n' | sort -rn | tail -n +6 | cut -d' ' -f2)
echo "==> Deployed $TAG"
