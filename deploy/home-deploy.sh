#!/usr/bin/env bash
# Deploys to the home machine. See docs/self-hosting-cloudflare-tunnel.md.
#   deploy/home-deploy.sh            build and deploy origin/$DEPLOY_BRANCH (default main)
#   deploy/home-deploy.sh <tag>      roll back to an image tag built earlier (no build, no migrations)
set -Eeuo pipefail
BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$BASE"
BRANCH="${DEPLOY_BRANCH:-main}"

dc() { docker compose --env-file .env.production -f docker-compose.home.yml "$@"; }
[ -f .env.production ] || { echo "Missing $BASE/.env.production"; exit 1; }
PREVIOUS="$(cat .current-tag 2>/dev/null || true)"

if [ -n "${1:-}" ]; then
  echo "==> Rolling back to $1"
  IMAGE_TAG="$1" dc up -d --wait --wait-timeout 240 --remove-orphans
  echo "$1" > .current-tag
  exit 0
fi

if [ "${SKIP_PULL:-0}" != 1 ]; then
  echo "==> Updating code from origin/$BRANCH"
  git fetch --quiet origin "$BRANCH"
  git checkout --quiet "$BRANCH"
  git reset --hard --quiet "origin/$BRANCH"
fi
export IMAGE_TAG="$(git rev-parse --short=12 HEAD)"

echo "==> Building $IMAGE_TAG"
dc build

echo "==> Starting Postgres and Redis"
dc up -d --wait postgres redis

echo "==> Backing up before migrating"
./deploy/home-backup.sh predeploy

echo "==> Running migrations"
# Nothing has switched yet, so a failure here leaves the old version serving.
dc run --rm --no-deps -T api alembic upgrade head
# One process creates the LangGraph tables, so api/worker/beat don't race on a new database.
dc run --rm --no-deps -T api python -c \
  "import asyncio; from app.agents.base import bootstrap_checkpoint_tables as b; asyncio.run(b())"

echo "==> Switching to $IMAGE_TAG"
if ! dc up -d --wait --wait-timeout 240 --remove-orphans; then
  echo "!! $IMAGE_TAG is unhealthy. Recent logs:"
  dc logs --tail 40 api worker beat web || true
  if [ -n "$PREVIOUS" ] && [ "$PREVIOUS" != "$IMAGE_TAG" ]; then
    echo "!! Rolling back to $PREVIOUS (migrations are not reverted)"
    IMAGE_TAG="$PREVIOUS" dc up -d --wait --wait-timeout 240 --remove-orphans
  fi
  exit 1
fi
echo "$IMAGE_TAG" > .current-tag

echo "==> Cleaning up (keeps the current, previous and 3 more SalesPilot builds for rollback)"
# Only this project's images: other images on the machine are left alone.
for repo in salesvector-api salesvector-web; do
  docker images "$repo" --format '{{.Tag}}' \
    | grep -vx -e "$IMAGE_TAG" -e "${PREVIOUS:-none}" | tail -n +4 \
    | xargs -r -I{} docker rmi "$repo:{}" >/dev/null || true
done
docker image prune -f >/dev/null || true   # dangling layers only
echo "==> Deployed $IMAGE_TAG"
