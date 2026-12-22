# Deploying to Cloud Run

CarePath runs on Google Cloud Run as one service. Merging to `main` deploys it to [staging](#staging), and then to the live site;
nothing is run by hand.

**Live:** https://jf4.dev/carepath (https://carepath-358109219573.us-central1.run.app)

Settings and the on/off switch are in [`deploy/targets.json`](../deploy/targets.json). The design is in
[design-dual-deploy.md](design-dual-deploy.md).

| To | Do this |
|---|---|
| Deploy a change | Merge it to `main` |
| Switch it off or on | `make target-off t=cloudrun` or `make target-on t=cloudrun` (`t=staging` for staging), then merge |
| Deploy without staging, when staging is broken | `gh workflow run deploy.yml -f skip_staging=true` |
| Redeploy without a change | `gh workflow run deploy.yml` |
| Undo a bad deploy | Revert its pull request and merge |
| Watch a deploy | `gh run watch` |
| Try the same container locally | `make docker-run-combined`, then open http://localhost:8080 |
| Test the live API | `make test-triage` |

Switched off, the service still exists but answers nobody on the internet. To delete it, switch it off and merge, then
delete it in the [Cloud Run console](https://console.cloud.google.com/run?project=portfolio-demos-517703).

## Staging

A second service, `carepath-staging` (https://carepath-staging-358109219573.us-central1.run.app), deployed first on every merge.
The live site is deployed only if staging starts, is closed to everyone without its password, and answers a question. The live
site then runs the same image.

- **Data:** the sample data, in memory, the same at every deploy, with no database. These follow from the day it starts: the dates of the
  sample lab results, the children's growth measurements up to today and their ages, and the dates of chat logs.
- **No cost, no other secrets:** the chat answers with the mock model and the agents are scripted. Limits are Cloud Run's, as for the live site, but the
  chat's hourly limit for each account is off, because the browser tests ask more than that.
- **Browser tests:** after each deploy, all of `frontend_chat/tests` runs against staging in headless Chromium, and a failure stops the live site's
  deploy. It includes whole visits with nothing stubbed (`journeys.spec.js`), on a computer and a phone. A failed run keeps traces, videos and
  screenshots for 14 days on its page, with the password taken out first. To run them yourself:
  `cd frontend_chat && BASE_URL=https://carepath-staging-358109219573.us-central1.run.app GATE_PASSWORD=... npm run test:e2e`.
- **Password:** the browser asks for it before anything is shown. Any user name works. After 10 wrong passwords, an address waits five minutes.
  Scripts send it the same way (`curl -u carepath`), so they can't also send `Authorization: Bearer`; the app's cookie works.
- **Read the password:** [Secret Manager](https://console.cloud.google.com/security/secret-manager/secret/carepath-staging-password/versions?project=portfolio-demos-517703),
  or `gcloud secrets versions access latest --secret carepath-staging-password --project portfolio-demos-517703`.
- **Change it:** add a new version of the secret there, at least 16 characters, then run `gh workflow run deploy.yml`.
- **Check it by hand:** `GATE_PASSWORD=... python scripts/check_gate.py URL staging`.

The password is asked for only when `ENVIRONMENT` is `staging` or `uat`. With either, the app doesn't start without
`GATE_PASSWORD`, and any other value but empty or `production` stops it too.

## Limits to know about

- Chat history and the patient record are kept in memory. They're lost on every deploy and whenever the service has been quiet and shuts down.
- The first visit after a quiet spell is slower while it starts.
- One instance, 512 MiB. These settings keep the cost near zero.

## The live model

Answers come from a model hosted by Hugging Face (`HF_CHAT_MODEL`), paid from the account's prepaid credit. Keep
automatic recharge off: requests then stop when the credit runs out. `TRIAGE_MAX_PER_DAY` limits questions per day, but the
count restarts with the service.

If one provider of the model is busy or gone, another one is asked, and the chat answers 503 when none of them does. See
[Which model](design-agents.md#which-model).

To go back to the mock answer, set `"DEFAULT_LLM_MODE": "mock"` in `deploy/targets.json` and merge.

The token is stored in Google Secret Manager, set up once by the account's owner:

1. Add credit at https://huggingface.co/settings/billing.
2. [Create a token](https://huggingface.co/settings/tokens/new?preset=inference&displayName=carepath-cloudrun) that can only
   call Inference Providers.
3. In [Cloud Shell](https://shell.cloud.google.com/?project=portfolio-demos-517703&show=terminal), run this as one line. It asks
   for the token and doesn't show it.

   ```bash
   gcloud config set project portfolio-demos-517703 && gcloud services enable secretmanager.googleapis.com && read -rsp "Paste the Hugging Face token, then press Enter: " T && echo && printf %s "$T" | gcloud secrets create carepath-hf-api-token --data-file=- && unset T && gcloud secrets add-iam-policy-binding carepath-hf-api-token --member serviceAccount:demo-runtime@portfolio-demos-517703.iam.gserviceaccount.com --role roles/secretmanager.secretAccessor > /dev/null && echo DONE
   ```

4. In `deploy/targets.json`, set `"DEFAULT_LLM_MODE": "hosted"` and
   `"secrets": {"HF_API_TOKEN": "carepath-hf-api-token:latest"}`, then merge.

The key for Jev, `carepath-typesafe-api-key`, works the same way. Without it the app runs, and there are no second opinions.

To replace the token, add a new version of the secret in the
[console](https://console.cloud.google.com/security/secret-manager?project=portfolio-demos-517703), then run
`gh workflow run deploy.yml`.

## When the live check fails

The live chat is asked one real question after every deploy ([deploy.yml](../.github/workflows/deploy.yml)) and once a day
([live-check.yml](../.github/workflows/live-check.yml)). Either one fails only if a second try fails too. GitHub emails about a
failed run. To run it yourself, with any copy's address:

```bash
python scripts/live_check.py https://jf4.dev/carepath
```

- **"no model provider answered":** the app is fine, and every provider is in trouble. The log names each one and what it answered.
- **"NOT OFFERED", in the daily run's second job:** a provider that we name has dropped the model. The chat may still answer through
  another one. Choose a replacement as in [models.md](models.md#choosing-the-hosted-model), then set `HF_CHAT_MODEL`,
  `HF_FALLBACK_PROVIDERS` or `AGENT_MODEL`.
- **Anything else:** read the log.

The log of the questions and the providers from the last day:

```bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="carepath" AND (textPayload:"/api/triage" OR textPayload:"carepath_common.providers" OR textPayload:"No provider answered")' --project portfolio-demos-517703 --freshness=1d --limit=50 --format='value(timestamp,textPayload)'
```

## The agents

- **Cost:** a case takes about 7 model calls and costs about $0.0004. `AGENT_CASES_PER_DAY` (100) and `AGENT_MAX_COST_USD` ($0.01 a case) keep a day
  under $1, whatever visitors do. The count restarts with the service. It's the same prepaid credit as the chat's.
- **Database:** visitors' cases, queues, inboxes and switches are kept in CarePath's own Neon project, so they survive a restart. The connection string is
  the secret `carepath-agents-database-url`. To replace it, save the new pooled string and run the script, then `gh workflow run deploy.yml`:

  ```bash
  security add-generic-password -U -s carepath-neon-url -a "$USER" -w && python3 scripts/set_secrets.py neon
  ```

  If the database can't be reached at the start, the app uses memory, and says so in its log and on the page. To switch it off, take
  `AGENTS_DATABASE_URL` out of `secrets` in `deploy/targets.json` and merge.
- **Recorded runs** come with the app. `python evals/agent_runs.py --repeat 5 --save` records a new set.

## MongoDB and Postgres

What is kept where, and how to switch each on or off: [databases.md](databases.md).
