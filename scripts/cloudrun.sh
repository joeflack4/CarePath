#!/usr/bin/env bash
# Deploys one target of deploy/targets.json to Cloud Run, or closes it.
#   scripts/cloudrun.sh deploy TARGET [IMAGE]   without IMAGE, builds one from this folder
#   scripts/cloudrun.sh agents TARGET [IMAGE]   deploys its copy of the agent service, from agents/. Before the app
#   scripts/cloudrun.sh off TARGET              closes both to the internet. Nothing is deleted
#   scripts/cloudrun.sh previous TARGET         prints the image that worked before the one it runs now
# runs_on of the target says which of the two parts are on Cloud Run (both, unless it says otherwise):
#   agents "aws": no agent service here, and the app gets AGENT_SERVICE_URL from AWS_AGENTS_URL
#   app "eks": no app here ("deploy" refuses), and the agent service calls the app at APP_ON_AWS_URL
# Needs PROJECT_ID, PROJECT_NUMBER, REGION, RUNTIME_SA and BUILDER_SA. In GitHub Actions it sets the outputs
# "url" and "image", or "agents_image". Used by the workflows deploy.yml, deploy-copy.yml and rollback.yml.
set -euo pipefail

ACTION="$1"
TARGET="$2"
IMAGE="${3:-}"
SERVICE="$(jq -er --arg t "$TARGET" '.[$t].service' deploy/targets.json)"
WHERE=(--project "$PROJECT_ID" --region "$REGION")

# A target without runs_on has both parts here
APP_ON="$(jq -r --arg t "$TARGET" '.[$t].runs_on.app // "cloudrun"' deploy/targets.json)"
AGENTS_ON="$(jq -r --arg t "$TARGET" '.[$t].runs_on.agents // "cloudrun"' deploy/targets.json)"
# Nothing runs the aws deployment's workflow for it, so its switch is checked here
if [ "$TARGET" = "aws" ] && [ "$ACTION" != "off" ] && [ "$(jq -r .aws.enabled deploy/targets.json)" != "true" ]; then
  echo "::error::The aws deployment is switched off in deploy/targets.json"; exit 1
fi

# Empty unless this target's agents run in the agent service. Without it, the app uses its own loop
AGENTS="$(jq -r --arg t "$TARGET" '.[$t].agents | select(.enabled) | .service' deploy/targets.json)"

if [ "$ACTION" = "off" ]; then
  for NAME in "$SERVICE" $(jq -r --arg t "$TARGET" '.[$t].agents.service // empty' deploy/targets.json); do
    FOUND="$(gcloud run services list "${WHERE[@]}" --filter "metadata.name=$NAME" --format 'value(metadata.name)')"
    if [ -z "$FOUND" ]; then echo "$NAME isn't deployed"; continue; fi
    gcloud run services update "$NAME" "${WHERE[@]}" --ingress internal --quiet
  done
  exit 0
fi

# A setting as this target's app has it: from deploy/targets.json, or else config.yaml
setting() {
  jq -er --arg t "$TARGET" --arg name "$1" '.[$t].env[$name] // empty' deploy/targets.json || sed -nE "s/^  $1: ([^ ]+).*/\1/p" config.yaml
}

describe_image() {
  gcloud run services describe "${1:-$SERVICE}" "${WHERE[@]}" --format 'value(spec.template.spec.containers[0].image)'
}

if [ "$ACTION" = "previous" ]; then
  NOW="$(describe_image)"
  gcloud run revisions list --service "$SERVICE" "${WHERE[@]}" --format json | jq -er --arg now "$NOW" '
    [sort_by(.metadata.creationTimestamp) | reverse[]
      | select(any(.status.conditions[]; .type == "Ready" and .status == "True")) | .spec.containers[0].image
      | select(. != $now)][0] // error("There is no earlier version")'
  exit 0
fi

if [ "$ACTION" = "deploy" ] && [ "$APP_ON" = "eks" ]; then
  echo "::error::The app of $TARGET runs on EKS (make aws-up), not on Cloud Run"; exit 1
fi
if [ "$ACTION" = "agents" ] && [ "$AGENTS_ON" = "aws" ]; then
  echo "The agents of $TARGET run on AWS: no agent service on Cloud Run"; exit 0
fi

URL="https://$SERVICE-$PROJECT_NUMBER.$REGION.run.app"
# The app's address, which the agent service calls its tools at
if [ "$APP_ON" = "eks" ]; then
  if [ -z "${APP_ON_AWS_URL:-}" ]; then echo "::error::Set APP_ON_AWS_URL to the address of the app on AWS (make aws-status)"; exit 1; fi
  URL="${APP_ON_AWS_URL%/}"
fi
ENV_FILE="$(mktemp)"
trap 'rm -f "$ENV_FILE" "$ENV_FILE.new" "$ENV_FILE.both"' EXIT

# Staging's agent service has no secrets in deploy/targets.json. Its keys are made here at each deploy, and the app gets them from it.
# Anyone who may look at the service in Google Cloud can read them, but they open only staging, which has made-up data and no paid model
OWN_KEYS="$(jq -r --arg t "$TARGET" '.[$t].agents | select(.enabled and .secrets == null) | "yes"' deploy/targets.json)"

agents_with_own_keys() {
  export KEY PASS  # For jq. As an argument, other programs could see them
  KEY="$(openssl rand -hex 32)"
  PASS="$(openssl rand -hex 32)"
  if [ -n "${GITHUB_ACTIONS:-}" ]; then printf '::add-mask::%s\n' "$KEY" "$PASS"; fi
  # The model is the app's own scripted one, so nothing is paid (features/agents/service_model.py)
  # It has no database, so it can't have the help assistant either: the empty AGENTS_HELP_FILE switches that off
  jq --arg t "$TARGET" --arg url "$URL" '.[$t].agents.env + {AGENTS_TOOLS_URL: "\($url)/agent-tools", AGENTS_MODEL: "scripted",
    AGENTS_MODEL_URL: "\($url)/agent-model", AGENTS_MODEL_API_KEY: env.KEY, AGENTS_APP_KEY: env.KEY, AGENTS_PASS_KEY: env.PASS,
    AGENTS_HELP_FILE: ""}' \
    deploy/targets.json > "$ENV_FILE"
  IDENTITY="$RUNTIME_SA"
  SECRET_ARGS=(--clear-secrets)
}

agents_with_secrets() {
  # The same model as the app's, "name:provider", and the first other provider of it
  if [ "$(setting USE_SECOND_MODEL)" = "true" ]; then FROM_SETTINGS=(SECOND_MODEL SECOND_FALLBACK_PROVIDERS)
  else FROM_SETTINGS=(AGENT_MODEL HF_FALLBACK_PROVIDERS); fi
  MODEL="$(setting "${FROM_SETTINGS[0]}")"
  if [[ "$MODEL" != *:* ]]; then echo "::error::${FROM_SETTINGS[0]} in config.yaml names no provider"; exit 1; fi
  BACKUP="$(setting "${FROM_SETTINGS[1]}" | tr ',' '\n' | grep -vx "${MODEL##*:}" | head -n 1)"
  jq --arg t "$TARGET" --arg tools "$URL/agent-tools" --arg model "$MODEL" --arg backup "${MODEL%:*}:$BACKUP" \
    '.[$t].agents.env + {AGENTS_TOOLS_URL: $tools, AGENTS_MODEL: $model, AGENTS_BACKUP_MODELS: $backup}' deploy/targets.json > "$ENV_FILE"
  SECRETS="$(jq -r --arg t "$TARGET" '.[$t].agents.secrets | to_entries | map("\(.key)=\(.value)") | join(",")' deploy/targets.json)"
  IDENTITY="$(jq -er --arg t "$TARGET" '.[$t].agents.identity' deploy/targets.json)@$PROJECT_ID.iam.gserviceaccount.com"
  SECRET_ARGS=(--set-secrets "$SECRETS")
}

if [ "$ACTION" = "agents" ]; then
  if [ -z "$AGENTS" ]; then echo "The agents of $TARGET use the app's own loop"; exit 0; fi
  if [ -n "$OWN_KEYS" ]; then agents_with_own_keys; else agents_with_secrets; fi
  if [ -n "$IMAGE" ]; then FROM=(--image "$IMAGE")
  else FROM=(--source agents --build-service-account "projects/$PROJECT_ID/serviceAccounts/$BUILDER_SA"); fi
  # The limits in dollars are in deploy/targets.json. Don't raise them, or these, without asking Joe
  gcloud run deploy "$AGENTS" "${FROM[@]}" "${WHERE[@]}" \
    --service-account "$IDENTITY" --no-invoker-iam-check --ingress all \
    --min-instances 0 --max-instances 1 --concurrency 20 --timeout 150 \
    --cpu 1 --memory 512Mi --env-vars-file "$ENV_FILE" "${SECRET_ARGS[@]}" --quiet
  curl -fsS --retry 10 --retry-delay 3 --retry-all-errors "https://$AGENTS-$PROJECT_NUMBER.$REGION.run.app/api/health"
  echo "agents_image=$(describe_image "$AGENTS")" >> "${GITHUB_OUTPUT:-/dev/null}"
  exit 0
fi
# APP_URL is the service's own address, for things like sign-in redirects. JSON is valid YAML.
jq --arg t "$TARGET" --arg url "$URL" '.[$t].env + {APP_URL: $url}' deploy/targets.json > "$ENV_FILE"
SECRETS="$(jq -r --arg t "$TARGET" '.[$t].secrets | to_entries | map("\(.key)=\(.value)") | join(",")' deploy/targets.json)"
if [ "$AGENTS_ON" = "aws" ]; then
  if [ -z "$AGENTS" ] || [ -n "$OWN_KEYS" ]; then echo "::error::With agents on AWS, $TARGET needs agents.secrets for their keys"; exit 1; fi
  # Not "${VAR:?}": with the trap above, the bash on a Mac would still exit 0
  if [ -z "${AWS_AGENTS_URL:-}" ]; then echo "::error::Set AWS_AGENTS_URL to the address of the agents on AWS (make aws-status)"; exit 1; fi
  AGENTS_URL="$AWS_AGENTS_URL"
elif [ -n "$AGENTS" ]; then
  AGENTS_URL="https://$AGENTS-$PROJECT_NUMBER.$REGION.run.app"
fi
if [ -n "$AGENTS" ]; then
  jq --arg url "${AGENTS_URL%/}" '. + {AGENT_SERVICE_URL: $url}' "$ENV_FILE" > "$ENV_FILE.new"
  mv "$ENV_FILE.new" "$ENV_FILE"
fi
if [ -n "$OWN_KEYS" ]; then
  gcloud run services describe "$AGENTS" "${WHERE[@]}" --format json | jq -e '[.spec.template.spec.containers[0].env[] | {(.name): .value}]
    | add | {AGENT_SERVICE_APP_KEY: (.AGENTS_APP_KEY // error("no key")), AGENT_SERVICE_PASS_KEY: (.AGENTS_PASS_KEY // error("no key"))}' > "$ENV_FILE.new"
  jq -s '.[0] + .[1]' "$ENV_FILE" "$ENV_FILE.new" > "$ENV_FILE.both"
  mv "$ENV_FILE.both" "$ENV_FILE"
elif [ -n "$AGENTS" ]; then
  SECRETS="$SECRETS$(jq -r --arg t "$TARGET" '.[$t].agents.secrets
    | ",AGENT_SERVICE_APP_KEY=\(.AGENTS_APP_KEY),AGENT_SERVICE_PASS_KEY=\(.AGENTS_PASS_KEY)"' deploy/targets.json)"
  SECRETS="${SECRETS#,}"
fi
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

DEPLOYED="$(describe_image)"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  printf 'url=%s\nimage=%s\n' "$URL" "$DEPLOYED" >> "$GITHUB_OUTPUT"
fi
echo "Deployed $SERVICE at $URL"
echo "- **$TARGET** runs \`$DEPLOYED\`, deployed from commit ${GITHUB_SHA:-unknown}" >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
