# Design: experiments

**Status:** the base and a first small experiment are built ([#120](https://github.com/joeflack4/CarePath/issues/120)). The questions about what the chat should refuse are next
([#121](https://github.com/joeflack4/CarePath/issues/121)), then the pages ([#122](https://github.com/joeflack4/CarePath/issues/122), [#123](https://github.com/joeflack4/CarePath/issues/123)).
**Tracks:** [#119](https://github.com/joeflack4/CarePath/issues/119)

An experiment asks the live chat a fixed set of questions, judges every answer, and keeps everything: the numbers, and each conversation behind them.
All questions are our own, and all patients are synthetic.

## Words

| Word | Meaning |
|---|---|
| **Experiment** | Something we want to know, such as "Does the chat give the right facts?", with its questions and measures. Written in code |
| **Part** | Some of its questions, asked together. An experiment can have a part for improving the chat and one kept aside for measuring |
| **Run** | One time that a part was asked, with a date, versions, cost and totals |
| **Session** | One conversation in a run: the question, the answer, how it was judged and why |
| **Measure** | One thing that is judged, with successes and failures |

## Principles

1. **The same code as for a visitor.** A run calls the chat's own functions, with the same record, prompt, model and settings. Nothing is imitated.
2. **Real numbers only.** A rate comes with its counts and a range. What wasn't recorded says so, and is never filled in.
3. **A failed call isn't a wrong answer.** It's shown, and left out of the rates.
4. **An unfinished run doesn't count.** Nor does one where more than 5% of the questions failed, because the rest may not be typical.
5. **Only like is compared with like.** Runs with other questions or another judge belong to another series.
6. **Anyone can check.** Each session keeps what the chat knew about the patient at that moment, so an answer can be judged again later.

## A run, step by step

Cloud Run works only while it handles a request. So nothing runs in the background:

1. `POST /experiments/runs` saves an empty run. It asks nothing yet.
2. `POST /experiments/runs/{id}/step` asks the next four questions at the same time, judges them, saves them and answers with the new totals. It takes a few seconds.
3. [`evals/experiment_run.py`](../evals/experiment_run.py) repeats that until the run is finished. On GitHub, a workflow does so for the live site.

What can go wrong:

| | What happens |
|---|---|
| The script or the app stops | After two minutes without a step, the run is shown as `incomplete`. It can go on for two days, if the app hasn't been deployed again and nothing else has changed. Otherwise it stays incomplete |
| The app stops in the middle of a question | After two minutes, the next step asks that question again |
| A question gets no answer | It's tried again after all the others, three times at most. Then the session is `failed`, with the reasons |
| Every question of a step fails | The answer has a `problem`. Whoever runs it should wait a little, or stop |
| Only the judge fails | The answer is kept, and only the judging is repeated |
| Two steps at the same time | Each question is still asked once. Totals are always counted from the saved sessions |

**No trace in the chat:** a run doesn't use the visitors' daily limit, and its questions never appear in anyone's chat history.

## Who may start a run

**Any admin can read the results. Only the owner can start or continue a run,** because it costs money and anyone can sign in to the demo as the admin.

```bash
gh workflow run experiments.yml -f experiment=chat-facts                 # What it would cost. Starts nothing
```

```bash
gh workflow run experiments.yml -f experiment=chat-facts -f start=true   # A real run
```

- **The proof:** GitHub gives a running workflow a signed token that names the repository, the workflow file and the branch, and lasts a few minutes. The app checks GitHub's signature, the
  audience `carepath-experiments`, and that it's [`experiments.yml`](../.github/workflows/experiments.yml) on `main` ([`proof.py`](../features/experiments/proof.py)).
- **Why that's enough:** only somebody who can write to this repository can start a workflow, or change that file on `main`. A fork or a pull request gets a token with other names.
- **Why not a Google identity:** it would need a list of accounts, or a new service account with permission to act as it. This needs neither, and no key or email address is kept anywhere.
- **Other workflows,** such as one after a deploy: add them to `EXPERIMENT_WORKFLOWS` in `deploy/targets.json`. If it's empty, nobody can start a run.
- **On your own computer:** start the app with `EXPERIMENT_OPEN=true`, and then the admin may. It has no effect on Cloud Run.

## Limits

| Limit | Value | Setting |
|---|---|---|
| Cost of all runs in a day (UTC) | $0.05 | `EXPERIMENT_DAILY_USD` |
| Runs started in a day | 12 | `EXPERIMENT_RUNS_PER_DAY` |
| Questions in a run | 200 | `EXPERIMENT_MAX_SESSIONS` |
| Questions at the same time | 4 | `EXPERIMENT_AT_ONCE` |
| Runs kept | 300. Then no new one starts. Nothing is deleted by itself | `EXPERIMENT_KEEP_RUNS` |
| Runs at the same time | One | |

- **These come on top of the proof above,** in case of a mistake such as a workflow that starts again and again.
- **The day's cost is in the database,** so a restart doesn't reset it. Money is set aside before each question ($0.001, more than one can cost) and corrected
  afterwards. Questions asked at the same time therefore can't pass the limit together.
- **A run that needs more than is left today** doesn't start. One that reaches the limit on the way can go on the next day.
- **Without the database,** runs with a real model don't start: the results would be lost, and the limit couldn't be kept.
- **Cost** is what the provider charged, the check of the question included. If it didn't say, or no answer came, it's an estimate that is rather too high, marked as `cost_estimated`.

## Versions

Each run records all of these. If one changes, the run can't go on.

| Field | What |
|---|---|
| `app` | The Cloud Run revision, which names one deploy. `local` elsewhere |
| `prompt`, `prompt_fingerprint` | The prompt's version number, and a code that changes with the wording of the prompt, the check of the question and the fixed answers |
| `model`, `model_settings` | As the chat is set. `providers` in the run counts who really answered, or `not recorded` |
| `questions`, `questions_fingerprint` | The version of the questions, and a code that changes with their wording |
| `judge` | The version of the judging |

`series` in a run combines the experiment, part, questions and judge. **Compare runs, or join them with a line, only if their `series` is the same.** A new prompt, model or
app stays in the same series, because those differences are what we want to see. Mark them in a chart.

## Rates

- **Rate** = successes ÷ (successes + failures). `not_judged` counts sessions where nothing can be said, such as "which results are unusual?" for a child without any.
- **Range** (`low`, `high`): where the true rate probably lies, 95 times in 100 (Wilson score interval). 57 of 60 is 95%, and the range is 86% to 98%. If the ranges of two runs
  overlap a lot, the difference may be chance.
- The range covers only chance. It says nothing about questions that nobody thought of.

## The experiments

**Facts from the record** (`chat-facts`): the same five questions about each of five synthetic children, 25 sessions. Judged by code:

| Measure | Success |
|---|---|
| `right` | The answer has the fact that was asked for, or says that the record doesn't have it |
| `numbers` | Every number in the answer is in the record |
| `direction` | Nothing is called high, low or normal that isn't |

What it can't show: the questions are few, simple and in standard English. An answer to "which results are unusual?" passes when it names all of them, also if it names others
too. It's a check that nothing has broken more than a measure of quality.

**To add one,** write a module like [`chat_facts.py`](../features/experiments/chat_facts.py) and list it in `EXPERIMENTS` in [`features/experiments/__init__.py`](../features/experiments/__init__.py). Raise
`questions_version` or `judge_version` with every change to them.

## Storage

In the agents' Postgres database ([databases.md](databases.md)), or in memory without one:

| Collection | One record for |
|---|---|
| `experiment_runs` | Each run, with its totals |
| `experiment_sessions` | Each session, with its conversation |
| `experiment_records` | Each version of a patient's record that the chat was given. Sessions share them |
| `experiment_days` | Each day: money spent and runs started |

Only our questions, the model's answers and synthetic patients are in there. Nothing that a visitor typed.

**For agents later** ([#125](https://github.com/joeflack4/CarePath/issues/125)): `subject` says what is tested. A recorded run can have the same shape as a live one, with the turns of its
conversation, and `null` for what wasn't recorded.

## API

Under `/experiments`, for the admin only: 401 when not signed in, 403 for a patient. The two `POST` routes also need the header `X-Workflow-Token`, and answer 403 without it. On Cloud Run the paths start with `/api`. Times are ISO 8601 in UTC, money is in US dollars, rates are from 0 to 1.
On AWS the results can be read, but no run can start, because the chat is a separate service there.

| Route | Answer |
|---|---|
| `GET /experiments` | `{"items": [Experiment], ...Status}` |
| `GET /experiments/{id}` | `{"experiment": Experiment, "runs": [Run], ...Status}`. Newest first, all of them. Enough for the chart over time |
| `POST /experiments/runs` | Body `{"experiment", "part"}`. 201 with a `Run` |
| `POST /experiments/runs/{id}/step` | `{"run": Run, "problem": string or null}`. Repeat until `run.state` is `"finished"` |
| `GET /experiments/runs/{id}` | `{"run": Run, "sessions": [Session]}`, in the order of the questions, without the conversations |
| `GET /experiments/runs/{id}/sessions/{n}` | One `Session` with everything. `n` counts from 1 |

Errors are `{"detail": "words to show"}`: 404 for something unknown, 409 if a run can't start or go on now, 429 if a limit is reached.

**The page has no button to start a run.** It says how runs are started, and can show one that is going on by reading it again every few seconds.

**A script that runs one** calls `step` again and again. It stops when there is a `problem`. If a step changed nothing and there is no problem, somebody else is asking the last questions: wait a few seconds.

```ts
interface Status {
  can_run: boolean              // Whether the owner could start one here, not whether this visitor may
  why_not: string | null        // Why not. Limits aren't included
  real_model: boolean           // false: answers come from a script (mock mode). Say so
  model: string | null
  survives_restart: boolean     // false: results are only in memory
  limits: {
    daily_usd: number; spent_today_usd: number; left_today_usd: number
    runs_left_today: number; resets_at: string; sessions_per_run: number
  }
}

interface Experiment {
  id: string; title: string; question: string; subject: string   // "chat"
  about: string
  limits: string                // What its numbers can't show, in words
  questions_version: number; judge_version: number
  measures: MeasureInfo[]
  parts: {
    id: string; title: string; about: string
    purpose: 'measure' | 'improve'   // "improve": used while changing the chat, so its numbers look better than they are
    sessions: number
    expected_usd: number        // About what a run costs
    latest: Run | null          // The newest run that counts. Its rates are the ones to show
  }[]
  runs: number                  // How many there are, unfinished ones too
  last_run: Run | null          // The newest one, whether or not it counts
}

interface MeasureInfo { id: string; title: string; success: string; judged_by: 'code' | 'model' }

interface Measure extends MeasureInfo {
  successes: number; failures: number; not_judged: number
  rate: number | null; low: number | null; high: number | null   // null: nothing to count
}

interface Run {
  id: string; experiment: string; part: string; part_title: string; purpose: 'measure' | 'improve'
  state: 'running' | 'incomplete' | 'finished'
  counted: boolean; why_not_counted: string | null      // Only counted runs belong in a chart
  can_continue: boolean; why_not_continue: string | null
  series: string                // Compare only runs with the same one
  started_by: { kind: 'workflow'; event: string; url: string } | { kind: 'local' }   // The url is the workflow's page on GitHub
  started_at: string; updated_at: string; finished_at: string | null
  live: boolean                 // Ran on Cloud Run
  real_model: boolean
  versions: {
    app: string; prompt: string | number | null; prompt_fingerprint: string
    model: string; model_settings: Record<string, string | number>
    questions: number; questions_fingerprint: string; judge: number
  }
  sessions_planned: number; sessions_done: number; sessions_failed: number
  measures: Measure[]
  providers: Record<string, number>   // Sessions for each, such as {"Cloudflare": 25} or {"not recorded": 25}
  cost_usd: number; cost_estimated: boolean
  median_seconds: number | null       // For one answer
  working_seconds: number             // For all steps together
}

interface Session {
  id: string; run: string; n: number
  state: 'asking' | 'waiting' | 'done' | 'failed'       // "waiting": it failed, and will be tried again
  question_id: string; patient: string; question: string
  results: Record<string, { success: boolean | null; why: string }>   // By measure. Only those it counts for. Empty until judged
  refused: boolean | null; provider: string | null      // null: the chat didn't say
  seconds: number | null; cost_usd: number; cost_estimated: boolean
  tries: number; claimed_at: string; started_at: string; finished_at: string | null
  // Only for one session:
  expected?: string
  turns?: ({ role: 'user'; text: string; at: string } |
           { role: 'assistant'; text: string; at: string; seconds: number; provider: string | null
             refused: boolean | null; reason: string | null })[]
  errors?: { at: string; error: string }[]
  record?: string | null        // The rules and the patient's record as the model saw them
}
```

## What the chat offers

[`features/experiments/chat.py`](../features/experiments/chat.py) is the only file that touches the chat's code. It calls the same function as `POST /triage`, in
[`service_chat/services/answer.py`](../service_chat/services/answer.py), which does everything except the visitors' limit and the history. So whatever happens to a visitor's
question, such as [the check that it belongs here](design-agents.md#what-the-chat-answers), happens in an experiment too:

```python
async def answer_question(data_api, mrn: str, question: str, mode: str) -> ChatAnswer
```

| Field of `ChatAnswer` | |
|---|---|
| `text` | Exactly what the visitor sees |
| `refused`, `reason` | Whether it's the fixed refusal, and why |
| `notice` | What `text` starts with when this may be an emergency. Such a question is never refused |
| `prompt_version` | |
| `model`, `provider` | Who really answered. No provider if a fixed rule refused before any model was asked |
| `cost_usd` | What the provider charged for all calls, the check included. `None` if it didn't say |
| `summary`, `messages` | The record, and what was sent to the model, for judging |
| `record_ms`, `unchecked` | How long reading the record took, and whether the check couldn't be reached |

It raises `NoAnswer` when no model answers. The fixed refusal is `REFUSAL` in [`service_chat/services/scope.py`](../service_chat/services/scope.py), so that a judge compares with the same words.
