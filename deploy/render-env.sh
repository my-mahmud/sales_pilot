#!/usr/bin/env bash
# Turns the Secrets Manager JSON (stdin) into a Docker Compose env file (stdout).
# Fails on anything that would not survive the conversion unchanged.
set -euo pipefail

JSON="$(cat)"
QUOTE="'"

fail() { printf '%s\n' "$@" >&2; exit 1; }

jq -e 'type == "object"' >/dev/null 2>&1 <<<"$JSON" || fail "The secret is not a JSON object"

BAD="$(jq -r --arg q "$QUOTE" 'to_entries[]
  | select((.key | test("^[A-Z][A-Z0-9_]*$") | not)
      or (.value | type == "object" or type == "array" or . == null)
      or (.value | tostring | contains($q) or contains("\\") or contains("\n") or contains("\r")))
  | .key' <<<"$JSON")"
[ -z "$BAD" ] || fail "Unusable (bad name, not plain text, or has a single quote, backslash or line break):" "$BAD"

MISSING="$(jq -r '. as $s | ["DOMAIN", "ACME_EMAIL", "ENVIRONMENT", "POSTGRES_PASSWORD",
  "JWT_SECRET_KEY", "CREDENTIALS_ENCRYPTION_KEY", "CORS_ORIGINS", "FRONTEND_URL", "API_BASE_URL",
  "STORAGE_BACKEND", "S3_BUCKET_NAME", "S3_REGION", "SECURE_COOKIES"][]
  | select(($s[.] // "" | tostring) == "")' <<<"$JSON")"
[ -z "$MISSING" ] || fail "Missing settings:" "$MISSING"

TODO="$(jq -r 'to_entries[] | select(.value | tostring | contains("CHANGE_ME")) | .key' <<<"$JSON")"
[ -z "$TODO" ] || fail "Still CHANGE_ME:" "$TODO"

# Hex only: the password is also part of the database URL.
jq -e '.POSTGRES_PASSWORD | tostring | test("^[0-9a-fA-F]{32,}$")' >/dev/null <<<"$JSON" \
  || fail "POSTGRES_PASSWORD must be hex (openssl rand -hex 32)"

# Empty settings are left out so the app uses its own defaults. Single quotes
# stop Compose from expanding $ in values.
jq -r --arg q "$QUOTE" 'to_entries[] | select((.value | tostring) != "")
  | .key + "=" + $q + (.value | tostring) + $q' <<<"$JSON"
