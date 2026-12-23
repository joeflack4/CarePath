#!/usr/bin/env bash
# Lets scheduled workflow runs on CarePath's main branch sign in to Google Cloud, for the nightly backup. Run once, by the project's owner:
#   scripts/allow_schedule.sh          # adds it
#   scripts/allow_schedule.sh --undo   # takes it away again
# The rule stays as it was for everything else: only the owner's repositories, only main, and only pushes and runs started by hand.
# It stops, and changes nothing, if the rule isn't the one it knows.
set -euo pipefail

PROJECT="${PROJECT_ID:-portfolio-demos-517703}"
RULE=(github --workload-identity-pool github --location global --project "$PROJECT")
BASE="assertion.repository_owner_id=='13045020' && assertion.ref=='refs/heads/main'"
OLD="$BASE && assertion.event_name in ['push', 'workflow_dispatch']"
NEW="$BASE && (assertion.event_name in ['push', 'workflow_dispatch'] || (assertion.event_name=='schedule' && assertion.repository_id=='1099287524'))"
if [ "${1:-}" = "--undo" ]; then FROM="$NEW" TO="$OLD"; else FROM="$OLD" TO="$NEW"; fi

now() { gcloud iam workload-identity-pools providers describe "${RULE[@]}" --format 'value(attributeCondition)'; }
FOUND="$(now)"
if [ "$FOUND" != "$TO" ]; then
  if [ "$FOUND" != "$FROM" ]; then
    echo "The rule isn't the one this script knows, so nothing was changed. It is: $FOUND"
    exit 1
  fi
  gcloud iam workload-identity-pools providers update-oidc "${RULE[@]}" --attribute-condition "$TO" --quiet > /dev/null
  if [ "$(now)" != "$TO" ]; then echo "The rule could not be changed"; exit 1; fi
fi
echo "The rule is now: $TO"
