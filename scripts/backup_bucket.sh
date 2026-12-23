#!/usr/bin/env bash
# Makes the private bucket for the nightly backups. Run once, by the owner of the Google Cloud project:
#   scripts/backup_bucket.sh
# Nothing in it can be public, and backups are deleted after 30 days. The workflow may only add files: not read, change or delete them.
# Running it again changes nothing.
set -euo pipefail

PROJECT="${PROJECT_ID:-portfolio-demos-517703}"
NUMBER="$(gcloud projects describe "$PROJECT" --format 'value(projectNumber)')"
BUCKET="gs://carepath-backups-$NUMBER"

if ! gcloud storage buckets describe "$BUCKET" --project "$PROJECT" > /dev/null 2>&1; then
  gcloud storage buckets create "$BUCKET" --project "$PROJECT" --location us-central1 \
    --uniform-bucket-level-access --public-access-prevention
fi
RULES="$(mktemp)"
trap 'rm -f "$RULES"' EXIT
echo '{"rule": [{"action": {"type": "Delete"}, "condition": {"age": 30}}]}' > "$RULES"
gcloud storage buckets update "$BUCKET" --lifecycle-file "$RULES" --quiet
gcloud storage buckets add-iam-policy-binding "$BUCKET" --role roles/storage.objectCreator \
  --member "serviceAccount:demo-deployer@$PROJECT.iam.gserviceaccount.com" > /dev/null
echo "$BUCKET is ready"
