#!/usr/bin/env bash
# Tests staging or UAT after a deploy: scripts/test_copy.sh TARGET URL. For .github/workflows/deploy-copy.yml. Needs PROJECT_ID.
# If it's open without its password, it is closed to the internet at once.
set -euo pipefail

TARGET="$1"
URL="$2"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"
SECRET="$(jq -er --arg t "$TARGET" '.[$t].secrets.GATE_PASSWORD | split(":")[0]' deploy/targets.json)"
MODE="$(jq -er --arg t "$TARGET" '.[$t].env.DEFAULT_LLM_MODE' deploy/targets.json)"
GATE_PASSWORD="$(gcloud secrets versions access latest --secret "$SECRET" --project "$PROJECT_ID")"
# Also as a browser sends it. Neither may show up in this public log
echo "::add-mask::$GATE_PASSWORD"
echo "::add-mask::$(printf 'carepath:%s' "$GATE_PASSWORD" | base64 | tr -d '\n')"
export GATE_PASSWORD

curl -s -o /dev/null --retry 10 --retry-delay 3 --retry-all-errors "$URL/"
if ! python scripts/check_gate.py "$URL" --closed; then
  scripts/cloudrun.sh off "$TARGET"
  exit 1
fi
python -u scripts/check_gate.py "$URL" "$TARGET" | tee -a "$SUMMARY"
python -u scripts/live_check.py "$URL" --model "$MODE" --tries 2 --wait 30 | tee -a "$SUMMARY"

python -u scripts/check_own_database.py "$URL" "${COPIED_RUNS:-0}" | tee -a "$SUMMARY"
python -u scripts/check_agents.py "$URL" "$TARGET" | tee -a "$SUMMARY"

# UAT has the real model and copied data, so only whole visits, which expect no exact words or numbers
TESTS=()
if [ "$TARGET" = "uat" ]; then
  TESTS=(journeys.spec.js)
fi
# The results are cleaned even after a failure: a trace holds the password, and anyone can download it
FAILED=0
(cd frontend_chat && npm ci && npx playwright install --with-deps chromium &&
  BASE_URL="$URL" npm run test:e2e -- ${TESTS[@]+"${TESTS[@]}"}) || FAILED=1
python scripts/scrub_test_results.py frontend_chat/test-results
if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "cleaned=true" >> "$GITHUB_OUTPUT"; fi
exit "$FAILED"
