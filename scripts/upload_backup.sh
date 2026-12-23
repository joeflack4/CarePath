#!/usr/bin/env bash
# Adds a file to the bucket for backups: scripts/upload_backup.sh FILE. For .github/workflows/backup.yml. Needs PROJECT_NUMBER.
# It uses the API directly, because the workflow may only add files, and gcloud wants to look first. It never replaces a file.
set -euo pipefail

FILE="$1"
NAME="$(basename "$FILE")"
BUCKET="carepath-backups-$PROJECT_NUMBER"
API="${STORAGE_API:-https://storage.googleapis.com}"
ANSWER="$(mktemp)"
trap 'rm -f "$ANSWER"' EXIT

# The token goes in through standard input, so it isn't in the process list
CODE="$(printf 'header = "Authorization: Bearer %s"\n' "$(gcloud auth print-access-token)" | curl -sS --config - \
  --max-time 120 -o "$ANSWER" -w '%{http_code}' -H 'Content-Type: application/gzip' --data-binary "@$FILE" \
  "$API/upload/storage/v1/b/$BUCKET/o?uploadType=media&ifGenerationMatch=0&name=$NAME")"
if [ "$CODE" != 200 ]; then
  echo "::error::The backup was not stored: Google answered $CODE. If the bucket is missing, run scripts/backup_bucket.sh"
  exit 1
fi
if [ "$(jq -r .md5Hash "$ANSWER")" != "$(openssl md5 -binary "$FILE" | base64)" ]; then
  echo "::error::The stored backup differs from the file"
  exit 1
fi
echo "Stored gs://$BUCKET/$NAME, $(jq -r .size "$ANSWER") bytes"
