# Deploying to Cloud Run

CarePath runs on Google Cloud Run as one service. Merging to `main` deploys nothing. A deploy, `gh workflow run deploy.yml`, runs CI and takes it to the live site;
nothing is run by hand. When [staging](#staging) and [UAT](#uat) are switched on, it goes through them first.

**Staging and UAT are off since 2026-12-27,** because this is a demo without users (`enabled` in [`deploy/targets.json`](../deploy/targets.json)). Each deploy reads the switches.
While they're off, nobody can open them, the live site's images are built in its own deploy, and the browser tests run in CI only.

**Live:** https://jf4.dev/carepath (https://carepath-358109219573.us-central1.run.app)

Limits and models are in [`config.yaml`](../config.yaml). What differs for a copy, and the on/off switch, are in [`deploy/targets.json`](../deploy/targets.json). The design is in
[design-dual-deploy.md](design-dual-deploy.md).

| To | Do this |
|---|---|
| Deploy a change | Merge it to `main`, then `gh workflow run deploy.yml`, once for each batch of work |
| Test a risky change on staging and UAT first | `make target-on t=staging`, `make target-on t=uat`, merge, then deploy |
| Switch it off or on | `make target-off t=cloudrun` or `make target-on t=cloudrun` (or `t=staging`, `t=uat`), then merge |
| Deploy without staging and UAT, when staging is broken | `gh workflow run deploy.yml -f skip_staging=true` |
| Deploy without UAT, when UAT is broken | `gh workflow run deploy.yml -f skip_uat=true` |
| Go back to the version before, without a build | `gh workflow run rollback.yml`, then revert the bad change too |
| See which version is where | The summary on the deploy run's page |
| Redeploy without a change | `gh workflow run deploy.yml` |
| Undo a bad deploy | Revert its pull request, merge, then `gh workflow run deploy.yml` |
| Watch a deploy | `gh run watch` |
| Try the same container locally | `make docker-run-combined`, then open http://localhost:8080 |
| Test the live API | `make test-triage` |

A rollback brings back that version's `config.yaml` too, with `env` as `deploy/targets.json` has it now. Only the limits on `/triage`
are always the present ones: the workflow sets them, because versions from before `config.yaml` have none of their own.

Switched off, the service still exists but answers nobody on the internet. To delete it, switch it off and merge, then
delete it in the [Cloud Run console](https://console.cloud.google.com/run?project=portfolio-demos-517703).

## Staging

A second service, `carepath-staging` (https://carepath-staging-358109219573.us-central1.run.app), deployed first at every deploy.
The live site is deployed only if staging starts, is closed to everyone without its password, and answers a question. The live
site then runs the same image.

- **Data:** the sample data, in memory, the same at every deploy. The agents' cases are kept in a Neon database of staging's own. These follow from the day it starts: the dates of the
  sample lab results, the children's growth measurements up to today and their ages, and the dates of chat logs.
- **No cost:** its secrets are its password and its database's address (`carepath-staging-database-url`). The chat answers with the mock model. The agents run in
  an agent service of staging's own, `carepath-staging-agents`, which asks the app's scripted model. Limits are Cloud Run's, as for the live site, but the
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

## UAT

`carepath-uat` (https://carepath-uat-358109219573.us-central1.run.app) is for a person to try a change with real-looking data. It's deployed after staging,
with the same image, and the live site follows only if it works. It has a password of its own, `carepath-uat-password`, which works as staging's does.

- **Data:** the agents' cases and the experiments, copied from the live database into UAT's own at every deploy
  ([`copy_to_uat.py`](../scripts/copy_to_uat.py)). Whatever was done in UAT before is replaced. The patient record and chats are sample data in memory, as on the live site.
- **One way only:** the copy refuses a user that could change the live database. UAT itself never gets that address, or any secret of the live site.
- **All or nothing:** if the copy fails, UAT keeps its old data and version, and the live site isn't deployed.
- **What visitors typed:** the live database holds none of it. So that this stays true of the copy, only listed fields are copied, and a test fails when a new one
  appears. Rate limits and their address key are left out. Browsers' ids are replaced, so cases made on the live site are in UAT's database but in nobody's list there.
- **Model:** the real one, with its own token and small limits: 50 questions, 20 cases and 20 reviews a day.
- **Tests after a deploy:** closed without the password, one real question, the database and copied experiments are there, one agent case in the agent service, and the whole visits in `journeys.spec.js`.

**How it was set up,** once, by the owner of the accounts:

1. In [Neon](https://console.neon.tech), check that the account is on the Free plan. Make a new project, `carepath-uat`. A project of its own has its own free allowance
   ([limits](https://neon.com/docs/introduction/plans)) and can't slow the live one down.
2. Save its pooled connection string: `python3 scripts/set_secrets.py uat-neon`.
3. Make a user that can only read the live database, and save its address: `python scripts/set_secrets.py live-readonly`, with the app's Python.
4. Make a Hugging Face token that can only call Inference Providers, and save it: `python3 scripts/set_secrets.py uat-hf`.
   Create `carepath-uat-password` as for staging (readable by the app's and the workflow's accounts, 16 characters or more).
5. `make target-on t=uat`, then merge.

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

To go back to the mock answer, set `"DEFAULT_LLM_MODE": "mock"` in `deploy/targets.json`, merge and deploy.

The token is stored in Google Secret Manager, set up once by the account's owner:

1. Add credit at https://huggingface.co/settings/billing.
2. [Create a token](https://huggingface.co/settings/tokens/new?preset=inference&displayName=carepath-cloudrun) that can only
   call Inference Providers.
3. In [Cloud Shell](https://shell.cloud.google.com/?project=portfolio-demos-517703&show=terminal), run this as one line. It asks
   for the token and doesn't show it.

   ```bash
   gcloud config set project portfolio-demos-517703 && gcloud services enable secretmanager.googleapis.com && read -rsp "Paste the Hugging Face token, then press Enter: " T && echo && printf %s "$T" | gcloud secrets create carepath-hf-api-token --data-file=- && unset T && gcloud secrets add-iam-policy-binding carepath-hf-api-token --member serviceAccount:carepath-runtime@portfolio-demos-517703.iam.gserviceaccount.com --role roles/secretmanager.secretAccessor > /dev/null && echo DONE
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
  another one. What to do: [when a model goes away](runbook.md#when-a-model-goes-away).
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
  `AGENTS_DATABASE_URL` out of `secrets` in `deploy/targets.json`, merge and deploy.
- **Where it runs:** the clinic service agent's loop runs in CarePath's own copy of MultiPaaS, a separate agent service: `carepath-agents` for the live
  site and `carepath-uat-agents` for UAT, each with its own database, keys and Google identity. It calls CarePath back for every tool. See [design-agents.md](design-agents.md).
  - **Staging's copy,** `carepath-staging-agents`, needs no secret and no paid model. [`cloudrun.sh`](../scripts/cloudrun.sh) makes its keys at each deploy and gives
    them to the app. It keeps runs in memory, uses the app's Google identity, and asks the app's scripted model
    ([`service_model.py`](../features/agents/service_model.py)). After the deploy, one case with an approval has to end right. UAT and the live site then run the same image.
    To switch it off, set `"enabled": false` under `agents` of `staging`.
  - **Go back to the app's own loop:** set `"enabled": false` under `agents` of `cloudrun` in `deploy/targets.json`, merge and deploy.
  - **Newer version of the service:** copy the MultiPaaS image to `carepath-agents-base` first, because the registry deletes all but the newest 2 images of a
    name after a day. Then put the copy's tag and digest in `agents/Dockerfile`, run `evals/agent_runs.py` through it, and merge soon: the copy before it may be deleted.

    ```bash
    R=us-central1-docker.pkg.dev/portfolio-demos-517703/cloud-run-source-deploy; docker buildx imagetools create -t $R/carepath-agents-base:multipaas-SHORT_COMMIT $R/multipaas:COMMIT
    ```

  - **"The agent service has version … of the agent" in the log:** the app and the service were deployed from different commits. A rollback goes back with the app
    only, so expect it then if the agent changed. Otherwise deploy again: `gh workflow run deploy.yml`. During a deploy it can show for a few minutes.
  - **Limits:** in dollars, for each case and each day, under `agents` in `deploy/targets.json`.
  - **How it was set up,** once: `python scripts/setup_agent_service.py uat`, then `cloudrun`, with the app's Python. `--dry-run` shows what it would do.
- **Recorded runs** come with the app. `python evals/agent_runs.py --repeat 5 --save` records a new set.

## The data hub

The [data hub](design-data-hub.md) is on for staging and the live site, and off for UAT (`ingestion.enabled` in [`deploy/targets.json`](../deploy/targets.json)).

When it's on and `runs_on.ingestion` is `cloudrun`, the Deploy workflow runs `scripts/cloudrun.sh hub TARGET` before the app:

- **Images:** `hub` and `hub-airflow`, built from the one `Dockerfile` in Cloud Build ([`cloudbuild-hub.yaml`](../deploy/cloudbuild-hub.yaml)) as the builder
  account. Staging builds them, and UAT and the live site run the same ones.
- **One service, one instance,** made from [`hub-service.jq`](../deploy/hub-service.jq): the hub's API, Kafka, Airflow (all parts in one container) and a
  Postgres for Airflow's own tables. 2 vCPU and 4 GiB in all. No instance runs while nobody uses it, and there's never more than one. The CPU stays allocated
  while the instance is up, since Airflow works between requests. A cold start takes 35 to 60 seconds, and Kafka and Airflow start empty.
- **Closed:** Google refuses a request without the identity of the app's runtime account before an instance starts. That account alone has `roles/run.invoker`
  on the service; the script replaces the whole policy at each deploy. The hub also asks for its key.
- **The app** gets `HUB_URL` and the secret `HUB_APP_KEY`. `scripts/cloudrun.sh off TARGET` closes the hub too. Switching only `ingestion.enabled` off leaves
  the old service there, closed and idle: delete it in the console.

### What it costs

Prices and free allowance from [Google's pricing page](https://cloud.google.com/run/pricing), read 2026-12-27 (us-central1, instance-based billing):
$0.000018 for a vCPU-second, $0.000002 for a GiB-second, and each month 240,000 vCPU-seconds and 450,000 GiB-seconds free for the billing account.

| | |
|---|---|
| An hour of the instance (2 vCPU, 4 GiB) | about $0.16 |
| What the free allowance covers | about 31 hours a month (memory runs out first; CPU would last 33) |
| The app's cap, `HUB_MINUTES_PER_DAY` = 60 in [`config.yaml`](../config.yaml) | at most 31 hours in a month of 31 days: just inside the free allowance |
| If it ran all month | about $110 more |

The cap counts 16 minutes for each start, for the minutes that the instance stays up after its last call. The margin is small: another service on the same
billing account with instance-based billing, or the extra CPU at each start, takes it past the allowance by cents. A rollback or a deploy starts an instance
that the cap doesn't count. The images in Artifact Registry (Airflow's is large) and the builds may add cents. **The CPU, the memory, the one instance and the
cap are money: ask Joe before raising any of them.**

### Turning it on, once

The account's owner does this, for each copy. It makes a database in the copy's Neon project, a key, and a Google identity that may read only those two:

```bash
python scripts/setup_hub.py cloudrun --dry-run
```

```bash
python scripts/setup_hub.py cloudrun
```

Then set `"enabled": true` under `ingestion`, merge, and ask Joe before the deploy.

## The guideline search

The [guideline search](design-guidelines.md) is on for the live site only (`guidelines.enabled` in [`deploy/targets.json`](../deploy/targets.json)). The Deploy workflow runs
`scripts/cloudrun.sh guidelines TARGET` before the app: it builds the `guidelines` image in Cloud Build ([`cloudbuild-guidelines.yaml`](../deploy/cloudbuild-guidelines.yaml)) and
deploys one small service, with an identity of its own.

- **Open to the internet,** because MCP clients can't sign in to Google. Every route but its health needs a key: the app's, or a personal one.
- **What it can read:** its database user, which can use only the schema `guidelines`, its key and the Hugging Face token. Nothing about patients.
- **Cost:** it's paid for only while it answers, inside Cloud Run's free allowance at its limits. The model calls are capped at `GUIDE_USD_PER_DAY`. **Money: ask Joe before raising any of them.**

**Turning it on, once.** The account's owner makes the database user, the key and the identity (`--dry-run` shows what it would do), and then fills the database:

```bash
python scripts/setup_guidelines.py cloudrun
```

```bash
GUIDE_DATABASE_URL="$(gcloud secrets versions access latest --secret carepath-guidelines-database-url)" python scripts/load_guidelines.py
```

The second one is also how new or changed documents reach the site: a deploy doesn't load them. **To switch it off,** set `enabled` to `false`, merge and deploy: the page is gone, and
the service is closed to the internet, so personal keys stop working too.

## MongoDB and Postgres

What is kept where, and how to switch each on or off: [databases.md](databases.md).
