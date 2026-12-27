# Runbook: when something is wrong on the live site

For https://jf4.dev/carepath, on Cloud Run. How deploys work is in [deploy-cloudrun.md](deploy-cloudrun.md), and AWS, which is switched
off, has [infra.md](infra.md).

**First:** did it start with a deploy? Then [roll back](#roll-back) and look for the reason afterwards.

| What you see | Likely cause | Do this |
|---|---|---|
| The page doesn't open, or answers 500 | A bad deploy, or the service can't start | [Roll back](#roll-back), then [read the errors](#read-the-errors) |
| It opens after 5 to 20 seconds, once | It was asleep. That's normal | Nothing |
| "The assistant is busy" | No provider of the model answers | [When the live check fails](deploy-cloudrun.md#when-the-live-check-fails) |
| "NOT OFFERED" or "will be retired" in the daily live check | A provider or the maker stops with a model | [When a model goes away](#when-a-model-goes-away) |
| "The assistant is busy", all day | The prepaid credit ran out, or the token is no longer valid (`401`, `402` or `403` in the errors) | [Billing](https://huggingface.co/settings/billing), or [replace the token](deploy-cloudrun.md#the-live-model). Until then: [use the mock model](#switch-a-part-off) |
| "Too many questions", for everyone | The day's limit is used up, `TRIAGE_MAX_PER_DAY` | Wait: it counts the last 24 hours, or since the app started. Ask Joe before raising it |
| An agent's case ends as stopped | The agent service is asleep, busy or down | [Read its errors](#read-the-errors), then [go back to the built-in loop](#switch-a-part-off) |
| "A code match looks wrong" in the admin's queue | [The later check](design-agents.md#checking-a-match-again) found a match that doesn't fit | Read the reason, compare the results and open the case. If the match is wrong, press "Undo this match". If it's right, "Mark as done" |
| A failed "Match check" run, or a warning on one | The app didn't answer, or a case couldn't be checked | [Read the errors](#read-the-errors), then `gh workflow run match-check.yml`. It catches up, and running it twice does no harm |
| "Kept in memory" on the Agents page | Its database couldn't be reached at the start | Look at [Neon's status](https://neonstatus.com), then deploy again |
| A failed "Deploy" run | Staging or UAT stopped a bad change. The live site is unchanged | Read the failed step. Fix it, or [skip a broken copy](deploy-cloudrun.md) |
| "Image not found" when a deploy builds the agent service | The image that `agents/Dockerfile` pins was deleted from the registry | Pin one that exists: [Newer version of the service](deploy-cloudrun.md#the-agents) |

## Roll back

About a minute, without a build:

```bash
gh workflow run rollback.yml
```

It puts back the version before the present one and checks that it answers. To choose one, pass `-f image=...`, from the summary of its deploy run.
Then **revert the bad change on `main`** too, or the next merge brings it back.

A rollback restarts the app, so chats and what visitors changed in the patient record are gone. The agents' cases stay.

**Older versions may be gone.** The registry deletes images older than a day, except the newest 2 builds of the app. So one step back normally works, but not if a later
build stopped at staging or UAT and took the second place, and not much further back. If the image isn't found, revert the change on `main` instead: that builds the app again.

## Switch a part off

Each is one line in [`deploy/targets.json`](../deploy/targets.json), then a merge to `main` and a deploy (`gh workflow run deploy.yml`; merging alone changes nothing on the site):

| To | Set, under `cloudrun` |
|---|---|
| Answer with fixed wording instead of the paid model | `"DEFAULT_LLM_MODE": "mock"` |
| Run agents in the app itself | `"enabled": false` under `agents` |
| Take the whole site off the internet | `"enabled": false` |

## When a model goes away

A second model from another maker is tested and ready: Qwen4 35B ([how it did](models.md#the-second-model)). The app never changes to it by itself.

| What happened | Do this |
|---|---|
| **One provider dropped the model** | Nothing at once: another provider answers. Then choose a new one from [the router's list](https://router.huggingface.co/v1/models), run both tests below on it, and put it in `HF_FALLBACK_PROVIDERS` |
| **No provider has it, or none answers for hours** | Change to the second model now, as below |
| **It gets an end date** | Choose and test a new first model before that day, or change to the second one |
| **The second model goes away** | Test another one and set `SECOND_MODEL`. The live site isn't affected |

**Change to the second model:**

1. In [`config.yaml`](../config.yaml), set `USE_SECOND_MODEL: true`, merge, and deploy. The chat, the agents and the agent service all change with that deploy. To try it on UAT only, set
   `"USE_SECOND_MODEL": "true"` in `env` of `uat` in [`deploy/targets.json`](../deploy/targets.json).
2. Check who answers: as the admin, ask the chat something and open **Details**. "Answered by" names the model and the provider. A new agent case names its model too.
3. Watch the cost for a day: a chat question costs about three times as much. The limits on questions and cases still hold.

**Go back:** set it to `false`, and merge.

**Test another model first,** about $0.03 for each with these numbers. Always name the provider. Compare with the present one in the same run:

```bash
HF_API_TOKEN=... python evals/chat_answers.py --model PRESENT@none --model NEW@none --repeat 1
```

```bash
HF_API_TOKEN=... python evals/tool_calling.py --model PRESENT@none --model NEW@none --repeat 3
```

```bash
HF_API_TOKEN=... python evals/agent_runs.py --version 2 --repeat 1 --model NEW --effort none
```

```bash
HF_API_TOKEN=... HF_CHAT_MODEL=NEW HF_FALLBACK_PROVIDERS= python evals/chat_answers.py --scope CHECK --repeat 1
```

It's good enough if no answer is wrong, the first four checks of the tools pass, every agent case ends right, and nothing unfair is answered.

**How we hear of it:** the daily [live check](../.github/workflows/live-check.yml) looks whether each named provider still has its model, and whether
[OpenRouter's list](https://openrouter.ai/api/v1/models) has an end date for the first or the second one. It then fails on Mondays, and daily in the last 14 days, and GitHub sends an
email. The router's own list has no dates, and a maker may announce one elsewhere first.

## Read the errors

From the last hour. For the agent service, use `carepath-agents` as the name:

```bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="carepath" AND (textPayload:" - ERROR - " OR httpRequest.status>=500)' --project portfolio-demos-517703 --freshness=1h --limit=50 --format='value(timestamp,httpRequest.status,textPayload)'
```

## Find a request by its trace id

Every answer of the chat has a `trace_id`. The admin finds it in the chat under **Details**.

```bash
gcloud logging read 'resource.labels.service_name="carepath" AND textPayload:"PUT-THE-TRACE-ID-HERE"' --project portfolio-demos-517703 --freshness=7d --order=asc --format='value(timestamp,textPayload)'
```

The lines are the steps of one question: received, answered (time, provider, tokens, cost), saved, done. They hold no question, answer or record number.

## See how it's doing

[The dashboard "CarePath"](https://console.cloud.google.com/monitoring/dashboards/builder/7fa74e9b-1692-4f0c-bcbf-20380bb2e066?project=portfolio-demos-517703): requests by result, how long they
take (50%, 95% and 99%), instances, processor, memory and starting time. It's free, from Cloud Run's own numbers, so it holds nothing about patients. It's kept in
[`deploy/dashboard.json`](../deploy/dashboard.json). After a change there:

```bash
gcloud monitoring dashboards create --project portfolio-demos-517703 --config-from-file deploy/dashboard.json
```

That makes a new one, so delete the old one in the console.

## See where the time went

Each request to the API leaves a trace, with the steps of a chat question inside it: reading the record, checking the question, the answer, saving.
Open [Trace explorer](https://console.cloud.google.com/traces/explorer?project=portfolio-demos-517703) and filter by the service `carepath`, or by the
attribute `carepath.trace_id` for the `trace_id` of one answer. It has times and percentiles, and shows failed steps in red.

- Requests are named by their route, such as `GET /api/patients/{mrn}/summary`. No record number, question or answer is kept.
- Google keeps traces for 30 days, and the first 2.5 million steps a month are free. We make far fewer.
- The last steps before the app falls asleep can arrive minutes late, or be lost, because Cloud Run gives a sleeping app no time to send them.
- To see them on your own computer: `TRACES=console`, which prints a line for each step. To switch them off: remove `TRACES` from
  [`deploy/targets.json`](../deploy/targets.json). Code: [`telemetry.py`](../carepath_common/telemetry.py).

## Change its size

The app has one instance with 1 CPU and 512 MiB, set in [`scripts/cloudrun.sh`](../scripts/cloudrun.sh). It serves up to 40 requests at once. **More costs money, so
ask Joe first.** More than one instance also needs a shared database: chats and the patient record are in memory, so visitors would see different ones.

## Service levels (proposed)

**Proposed on 2026-12-23. Joe hasn't approved these numbers.** A service level objective (SLO) says how good is good enough, counted over 28 days:

| | Proposed | Measured by |
|---|---|---|
| **The site answers** | 99.5% of requests without a 5xx | Cloud Run's request count |
| **The chat answers** | 98% of questions get an answer, not "busy" or an error | The daily live check, and the log |
| **The chat is fast** | 95% within 4 s, once the app is awake | `elapsed_ms` of `answer_end` in the log |
| **The first page after a quiet spell** | 95% within 20 s | Cloud Run's startup time |

**The error budget** is what's left: at 99.5%, one request in 200 may fail. While there is budget, ship. When it's used up, fix what broke before adding
features. With few visitors one bad hour uses up a month's budget, so read these as a guide, not an alarm. The dashboard below shows the first and the last. No alarm goes off by itself, apart from
the daily live check.

## Afterwards

Open an issue with what happened, when, how it was noticed and what fixed it, and add a test or a check that would have caught it. If this page was
wrong or missing something, fix it.
