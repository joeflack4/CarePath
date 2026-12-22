#!/usr/bin/env bash
# Deploys one target of deploy/targets.json to Cloud Run, or closes it.
#   scripts/cloudrun.sh deploy TARGET [IMAGE]   without IMAGE, builds one from this folder
#   scripts/cloudrun.sh off TARGET              closes it to the internet. Nothing is deleted
# Needs PROJECT_ID, PROJECT_NUMBER, REGION, RUNTIME_SA and BUILDER_SA. In GitHub Actions it sets the outputs
# "url" and "image". Used by .github/workflows/deploy.yml.
set -euo pipefail

ACTION="$1"
TARGET="$2"
IMAGE="${3:-}"
SERVICE="$(jq -er --arg t "$TARGET" '.[$t].service' deploy/targets.json)"
WHERE=(--project "$PROJECT_ID" --region "$REGION")

if [ "$ACTION" = "off" ]; then
  FOUND="$(gcloud run services list "${WHERE[@]}" --filter "metadata.name=$SERVICE" --format 'value(metadata.name)')"
  if [ -z "$FOUND" ]; then echo "$SERVICE isn't deployed"; exit 0; fi
  gcloud run services update "$SERVICE" "${WHERE[@]}" --ingress internal --quiet
  exit 0
fi

URL="https://$SERVICE-$PROJECT_NUMBER.$REGION.run.app"
ENV_FILE="$(mktemp)"
trap 'rm -f "$ENV_FILE"' EXIT
# APP_URL is the service's own address, for things like sign-in redirects. JSON is valid YAML.
jq --arg t "$TARGET" --arg url "$URL" '.[$t].env + {APP_URL: $url}' deploy/targets.json > "$ENV_FILE"
SECRETS="$(jq -r --arg t "$TARGET" '.[$t].secrets | to_entries | map("\(.key)=\(.value)") | join(",")' deploy/targets.json)"
if [ -n "$SECRETS" ]; then SECRET_ARGS=(--set-secrets "$SECRETS"); else SECRET_ARGS=(--clear-secrets); fi
if [ -n "$IMAGE" ]; then
  FROM=(--image "$IMAGE")
else
  FROM=(--source . --build-service-account "projects/$PROJECT_ID/serviceAccounts/$BUILDER_SA")
fi

# Don't raise the instance or memory settings without asking Joe: they keep the cost near zero.
gcloud run deploy "$SERVICE" "${FROM[@]}" "${WHERE[@]}" \
  --service-account "$RUNTIME_SA" --no-invoker-iam-check --ingress all \
  --min-instances 0 --max-instances 1 --concurrency 40 \
  --cpu 1 --memory 512Mi --env-vars-file "$ENV_FILE" "${SECRET_ARGS[@]}" --quiet

DEPLOYED="$(gcloud run services describe "$SERVICE" "${WHERE[@]}" --format 'value(spec.template.spec.containers[0].image)')"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  printf 'url=%s\nimage=%s\n' "$URL" "$DEPLOYED" >> "$GITHUB_OUTPUT"
fi
echo "Deployed $SERVICE at $URL"
