#!/usr/bin/env bash
# Replaces UAT's data with a copy of the live site's, for .github/workflows/deploy-copy.yml. Needs PROJECT_ID, PROJECT_NUMBER and REGION.
set -euo pipefail

SERVICE="$(jq -er .uat.service deploy/targets.json)"
FOUND="$(gcloud run services list --project "$PROJECT_ID" --region "$REGION" \
  --filter "metadata.name=$SERVICE" --format 'value(metadata.name)')"
if [ -n "$FOUND" ]; then # Without one, nothing can show the data yet
  python scripts/check_gate.py "https://$SERVICE-$PROJECT_NUMBER.$REGION.run.app" --closed
fi

secret() { gcloud secrets versions access latest --secret "$1" --project "$PROJECT_ID"; }
# The live one is read here only, with a user that can't write. UAT itself never gets it
SOURCE_DATABASE_URL="$(secret "$(jq -er .uat.copy_from deploy/targets.json)")"
TARGET_DATABASE_URL="$(secret "$(jq -er '.uat.secrets.AGENTS_DATABASE_URL | split(":")[0]' deploy/targets.json)")"
for url in "$SOURCE_DATABASE_URL" "$TARGET_DATABASE_URL"; do
  echo "::add-mask::$url"
  password="${url#*://}"; password="${password%%@*}"; password="${password#*:}"
  if [ -n "$password" ]; then echo "::add-mask::$password"; fi
done
export SOURCE_DATABASE_URL TARGET_DATABASE_URL
python -u scripts/copy_to_uat.py | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
