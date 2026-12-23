#!/usr/bin/env bash
# Backs up the live database, restores the backup into a throwaway one, and stores it. For .github/workflows/backup.yml.
# Needs PROJECT_ID, PROJECT_NUMBER and an empty Postgres at TRIAL_DATABASE_URL. The file is deleted from this computer in the end.
set -euo pipefail

SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"
FOLDER="$(mktemp -d)"
trap 'rm -rf "$FOLDER"' EXIT
FILE="$FOLDER/agents-$(date -u +%Y%m%dT%H%M%SZ).jsonl.gz"

# The user of this address can only read
SOURCE_DATABASE_URL="$(gcloud secrets versions access latest --project "$PROJECT_ID" \
  --secret "$(jq -er .uat.copy_from deploy/targets.json)")"
echo "::add-mask::$SOURCE_DATABASE_URL"
password="${SOURCE_DATABASE_URL#*://}"; password="${password%%@*}"; password="${password#*:}"
if [ -n "$password" ]; then echo "::add-mask::$password"; fi

SOURCE_DATABASE_URL="$SOURCE_DATABASE_URL" python -u scripts/backup_database.py save "$FILE" | tee -a "$SUMMARY"
TARGET_DATABASE_URL="${TRIAL_DATABASE_URL:-postgresql://postgres@127.0.0.1:5432/postgres}" \
  python -u scripts/backup_database.py restore "$FILE" | tee -a "$SUMMARY"
scripts/upload_backup.sh "$FILE" | tee -a "$SUMMARY"
