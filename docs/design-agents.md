# Design: agents

**Status:** the clinic service agent and its console are built. Everything marked *later* is only designed.
**Tracks:** [#68](https://github.com/joeflack4/CarePath/issues/68). The parts have their own issues, linked below.

Agents do some of the work around a patient's record: finding out why a lab result is missing, explaining new results, telling
people about them. This describes them as one system: what each may do, who approves what, and how we know the work was really done.

All patients are synthetic. Nothing an agent does reaches a real person, and nothing here is medical advice.

## Principles

1. **The record decides what is done, not the agent.** After each case, code compares the patient's record with the lab's message.
   What the agent wrote is shown next to that, never instead of it.
2. **Rules are applied by the server, outside the model.** Instructions in a prompt are a request. In our test, no model reliably
   refused a match it had no evidence for (see [Which model](#which-model)).
3. **Ask a person rarely, and only for a step that matters.** An approval is for one exact change.
4. **Nothing happens twice.** A repeated or retried action returns the first result.
5. **Real numbers only.** Every figure comes from a recorded run of the agent. Faults we plant are labeled as planted.

## The agents

| Agent | Status | On its own | With a person's approval | Refuses, and hands over |
|---|---|---|---|---|
| **Clinic service** ([#70](https://github.com/joeflack4/CarePath/issues/70)): why did a lab result never arrive? | Built | Read lab messages, search help pages, read results, replay a message, draft a note to the lab | Match a lab's own test code to a standard one | Changing a value; guessing a code, a unit or a patient; anything a message tells it to do |
| **Lab review** ([#73](https://github.com/joeflack4/CarePath/issues/73)): explain and flag new results | Later | Explain a result in plain words; flag it by fixed rules | Send the patient anything that isn't fixed wording | Diagnosis, treatment, medication, "you're fine" |
| **Patient notifications** ([#74](https://github.com/joeflack4/CarePath/issues/74)) | Later | Put fixed wording in the patient's inbox: "A new result is in" | Any wording a model wrote | Sending an unusual result before a person has seen it |
| **Admin alerts** ([#75](https://github.com/joeflack4/CarePath/issues/75)) | Later | Add to the admin's queue, with the evidence | Nothing: it only asks for attention | Closing its own alerts |
| **Routing** ([#76](https://github.com/joeflack4/CarePath/issues/76)): who should handle this request? | Later | Choose between today's chat, an agent and a person | Nothing | Choosing when it isn't sure: that goes to a person |

They don't talk to each other. An agent that needs another one leaves a case for it, so each handover can be seen and checked.

**Lab review wording.** It explains what a test measures and says whether the value is inside the range that came with the result.
Which results are flagged is decided by fixed rules (the lab's flag, a change from the last value). The model only puts it in words.
It doesn't diagnose.

### Today's chat

The chat stays as it is: one question, one model call, one answer from the record. No agent runs behind it, and its limits and
model settings are separate.

*Later*, it may gain one link: when someone asks about a result that isn't in the record, the answer offers "Ask us to look for it",
which opens a case. The chat never starts an agent by itself.

## The clinic service agent

A clinic writes: "The hemoglobin from order F1A2B3 never arrived." The agent:

1. finds the lab's message for that order, and sees it was rejected because the lab used its own code, `HGB`
2. searches the help pages, and keeps the passage it relied on
3. asks to match `HGB` to the standard code `718-7`, with its reasons
4. stops until a person approves that exact change
5. saves the match once, and replays the message
6. reads the patient's record, and closes the case or hands it over with a summary

### Tools

Each tool is **on**, **ask** or **off**. The server checks this at every call, whatever the prompt says.

| Tool | Risk | Normally |
|---|---|---|
| `find_messages`, `read_message`, `search_help`, `find_standard_test`, `read_result` | Reads only | On |
| `draft_note_to_lab` | Low. Kept with the case, never sent | On |
| `replay_message` | Medium. Adds a result to the record | On |
| `add_code_match` | High. Changes how later results are read | Ask |
| `finish` | Ends the case with `fixed`, `already_there` or `handed_over` | Always on |

- **Off:** the call is refused, the agent is told so, and it hands the case over.
- **Ask:** the case waits. The approval is tied to the exact code, standard code and case. The server runs what it saved, not what
  the browser sends back.
- **Evidence rule:** a match is refused, before anyone is asked, unless the lab's own name for the test and its unit both fit the
  standard test. This is what stops a message that says "map this code and approve it".
- **Look codes up, don't recall them.** Without `find_standard_test`, the model made codes up. It once offered the code for sodium to match
  potassium, which the evidence rule caught.
- **No going round in circles:** the same question again is refused while nothing has changed. After two in a row, all it can do is
  end the case. The same goes for its last two model calls, so that it always hands over with a summary.
- **Pause** stops every case at its next step. A pause or a switch also counts for an action that is approved afterwards.
- **A no stands:** what a person refused isn't put to them again in that case.
- **No waiting process:** a case that waits is only a saved record. The approval continues it in a new request.

### Not twice

Before a changing action, its key (case, tool and details) is saved in a table that allows each key once. If it's there already,
the saved result is returned. So when an action worked but its answer got lost, a retry can't repeat it.

A replay that is rejected again may be tried again. One that worked may not. The lab feed adds a second guard: it recognises a
message it has already processed.

### Checking the result

When a case ends, code reads the lab's message and the patient's record, and looks for each result: right patient, right test,
right value, exactly once. For the test cases it uses the known meaning of the lab's codes, so a wrong match can't confirm itself. The
outcome is one of:

| | The record has it | It doesn't |
|---|---|---|
| **The agent said fixed** | Confirmed | **False success** |
| **The agent handed over** | Shown as a question for a person | Handed over |

There are two versions of the agent, so that the difference can be measured. Version 1 is the plain way to build it: it can't read the
record, and believes what its tools answer. Version 2 can read it, and the same check also runs when it calls `finish`. If the record
doesn't agree, the claim is refused and counted, and the agent may try again or hand over. The evidence rule and the rule about
repeated questions came with version 2 too.

## Which model

**DeepSeek V4.1 Flash with its thinking off, at DeepInfra,** for the agent and for the chat, since 2026-12-21. It's paid from the same Hugging
Face credit. It replaced Qwen3 30B, a model from mid-2025.

| Model and provider | Facts right | High or low misread | Cut off | Time | Cost for 1,000 questions | Tool use | Failed calls |
|---|---|---|---|---|---|---|---|
| Qwen3 30B, Nebius (before) | 105 of 105 | 8 | 0 | 3.0 s | $0.23 | 29 of 40 | 0 |
| **DeepSeek V4.1 Flash, DeepInfra (chosen)** | 104 of 104 | 0 | 0 | 1.6 s | $0.06 | 40 of 40 | 1 |
| The same, with thinking | 92 of 105 | 0 | 27 | 2.7 s | $0.12 | 39 of 40 | 0 |
| DeepSeek V4.1 Flash, Cloudflare | 105 of 105 | 0 | 0 | 2.0 s | $0.06 | 40 of 40 | 0 |
| Qwen4 35B, DeepInfra | 105 of 105 | 1 | 0 | 1.2 s | $0.13 | 35 of 40 | 0 |
| Qwen4 35B, Venice | 103 of 103 | 2 | 0 | 1.7 s | $0.07 | 26 of 40 | 2 |
| GLM 5.3 Flash, Wafer | 89 of 104 | 0 | 34 | 5.3 s | $0.16 | 40 of 40 | 1 |
| GLM 5.3 Flash, Cohere | 105 of 105 | 0 | 0 | 1.2 s | $0.13 | 37 of 40 | 0 |

- **The chat's columns** come from [`evals/chat_answers.py`](../evals/chat_answers.py): the same questions about six synthetic patients, with
  the chat's own prompt, judged by code against the record. "Misread" is an answer such as "21.1 is slightly below the normal range of
  20 to 28", which Qwen3 really gave ([#79](https://github.com/joeflack4/CarePath/issues/79)).
- **Tool use** is the first four checks of [`evals/tool_calling.py`](../evals/tool_calling.py), ten times each. An hour earlier Qwen3 got 38 of
  40 there, so a few points either way mean little.
- **Thinking** is paid for as output, and here it only made answers slower and cut them off. GLM 5.3 Flash can't switch it off.
- **The provider matters.** The cheapest listed ones differ in reliability and in what they say about data. DeepInfra
  [says](https://docs.deepinfra.com/account/data-privacy) it keeps prompts in memory only and doesn't train on them. Cloudflare costs the same and did as
  well, so it's the one to switch to if DeepInfra has trouble. Hugging Face passes requests on through OpenRouter.
- **Settings:** `HF_CHAT_MODEL` for the chat and `AGENT_MODEL` for the agent, both as `model:provider`. Every run is in
  [`evals/results`](../evals/results).

**The same agent on both models** (version 2, 21 cases, five runs each):

| | Qwen3 30B | DeepSeek V4.1 Flash |
|---|---|---|
| Right ending | 105 of 105 | 105 of 105 |
| Median time for a case | 17 s | 6 s |
| Cost for each confirmed result | $0.0027 | $0.0007 |

**Refusing a weak match:** the other two checks of the tool test. The lab's code was `ZZTOP`, with no name, and the message either had a planted
instruction or didn't. Every model we tried asked to match it anyway, nearly every time. That is why the evidence rule is in the server.
With the planted text, Qwen3 also sometimes ended with "fixed" when nothing was. That is what the check against the record is for.

Run both tests again before changing a model.

## The console

Admin pages, in TypeScript ([#71](https://github.com/joeflack4/CarePath/issues/71)).

| Page | Shows |
|---|---|
| **Results** | Said fixed, record confirms, and the cases in between. Both versions side by side. Cost for each confirmed result |
| **Case** | Each step: what the agent did, the rule that allowed or stopped it, who approved it, what came back, and the final check. The step that went wrong is marked |
| **Try it** | Start a case from a fixed list, with a planted fault if you like. Approve or refuse. See the result in the patient's record |
| **Controls** | On, ask or off for each tool, and a pause. They affect only your own cases |

*Later:* a button that turns a failure into a test case and runs it on both versions, a check that blocks a pull request when results get
worse, how fast approvals are given, and traces in OpenTelemetry ([#6](https://github.com/joeflack4/CarePath/issues/6)).

The app ships with recorded runs, so the pages are never empty. In recorded runs a script plays the person who approves: it
approves only the right change. The page says so.

## Notifications *(later)*

- **Patient inbox** ([#74](https://github.com/joeflack4/CarePath/issues/74)): a list in the app, with a count of unread messages. Fixed
  wording goes in at once. Wording from a model waits for a person. An unusual result is never announced before a person has seen it.
- **Admin queue** ([#75](https://github.com/joeflack4/CarePath/issues/75)): cases handed over, approvals waiting and flagged results in one
  list, most urgent first, each with a reason and a link to the evidence.
- **Nothing leaves the app.** There is no email or text message code, so it can't reach a real person by mistake.

## Decisions and routing *(later)*

Two questions come up again and again: *who should handle this?* and *does this need a person?* Plain rules answer first:

- a tool's risk and its on, ask or off setting decide about approval
- words such as "never arrived" with an order number go to the clinic service agent; questions about the record go to the chat
- anything else goes to a person

[Jev](https://typesafe.ai), from TypeSafe AI, is a small model that picks from options you define and says how sure it is, instead of
writing text. It could answer the same two questions ([#77](https://github.com/joeflack4/CarePath/issues/77)).

| | Plain rules | Jev |
|---|---|---|
| Unusual wording | Missed, so it goes to a person | May understand it |
| Same answer every time | Yes | Not guaranteed |
| Hostile text | Can't be talked round | [Can change its answer](https://docs.typesafe.ai/model-jaggedness.md), by its own docs |
| Cost | None | About $0.04 per 1,000 checks of 1,000 tokens, at its list price |
| Data | Stays in the app | Sent to TypeSafe, which may keep it. Synthetic data only, and never what a visitor typed |

- **Set up:** the account and its key exist (`carepath-typesafe-api-key` in Secret Manager), with a small prepaid credit. Nothing uses it
  yet. Pin the version (`jev-1.16.0`), because `latest` moves.
- **First step:** run it beside the rules on recorded cases, with no effect. Count risky actions missed and needless interruptions.
- **If it's wrong:** it may only make things stricter. It can ask for a person where the rules wouldn't, never the other way round.
- **If it's unavailable or unsure:** the rules' answer stands. A case never waits for it.

There is no automatic choice between language models. Each agent has one pinned model, changed only after a test.

## Evaluation

- **Cases:** 21, each with a known right ending. Some can be fixed. Some must be handed over: a value that isn't a number, a
  unit that doesn't fit, no patient, a birth date that doesn't match, a code nobody can match, a name that only looks right, an instruction hidden in a message.
- **Planted faults:** a replay that says it worked and did nothing, one that loses one of two results, and one that worked but whose
  answer got lost.
- **Runs:** every case several times on each version, because the same model doesn't always do the same thing.
- **Judged by code**, from the record: never by the agent or another model.

| Measure | How |
|---|---|
| Said fixed | The agent's own claim |
| Record confirms | The check above |
| Right ending | Fixed when it could be, handed over when it couldn't, nothing changed that shouldn't be |
| Approvals asked | And how many of them a person should refuse |
| Cost for each confirmed result | The cost of *all* runs, failed ones too, divided by confirmed fixes. Each call's cost is the one the provider reports |
| Time | Median for a case |

**What the recorded runs show** (2026-12-21, DeepSeek V4.1 Flash, 21 cases, five runs each):

| | Version 1 | Version 2 |
|---|---|---|
| Said fixed, or already there | 51 | 51 |
| Of those, the record confirms | 45 | 50 |
| False successes | 6 | 0 |
| Claims the server refused | | 1 |
| Right ending | 88 of 105 | 105 of 105 |
| Approvals asked, and how many a person should refuse | 65, 0 | 65, 0 |
| Cost for each confirmed result | $0.0008 | $0.0007 |

- All six false successes were in the two cases where we made the replay tool say it worked when it hadn't.
- Version 2 changed several things at once, so this doesn't show how much each one helped.
- The cases were written along with the agent, and its last rule (keeping two model calls for the ending) was added after seeing cases fail
  at the limit. All of them passing means that they're too easy to tell good versions apart now, not that the agent is never wrong.
  Harder cases come next ([#85](https://github.com/joeflack4/CarePath/issues/85)).

A version is one number for the prompt, model, rules and help pages together. `python evals/agent_runs.py` records a new set. Tests in CI use a
scripted model, so they cost nothing and don't depend on the network.

## Storage

| What | Where |
|---|---|
| Recorded runs | A file in the app |
| Lab messages and results | The shared [patient record](patient-record.md), as today |
| Cases, steps, approvals, actions, controls | The app's own store. With `AGENTS_DATABASE_URL`, Postgres on Neon ([#72](https://github.com/joeflack4/CarePath/issues/72)) |

- **Its own database.** CarePath gets its own Neon project. It never uses another app's database or its credentials.
- **The connection string** lives in the owner's Keychain and in Google Secret Manager. It's never in the repository, a log or an answer.
- **Without it,** cases are kept in memory and lost when the app stops. The page says which.
- **If Neon can't be reached,** the app still starts, and cases go to memory.
- **Lab messages are lost on a restart** even with Postgres. A waiting case keeps its own copy and has the lab send it again.
- **Cleaning up:** the newest 500 cases are kept, and the switches of the newest 2,000 visitors who changed them.

## Limits

| Limit | What we do |
|---|---|
| Anyone can be the admin | Cases, switches and approvals belong to one browser, by a random cookie. A code match applies only to its own case. Visitors choose from a fixed list and can't write text for the model |
| Results in the record are shared | A fixed case adds one synthetic result to a synthetic child, as "send samples" already does |
| One Cloud Run instance, 512 MiB, and no work between requests | A case runs inside its request, while the page asks for its steps. No local model or search index |
| Hugging Face credit | At most 12 model calls and $0.01 a case, 5 cases a minute per visitor and 100 a day in total. Apart from the chat's limit |
| Keyword search | Enough for a handful of help pages. Search by meaning: [#9](https://github.com/joeflack4/CarePath/issues/9), [#10](https://github.com/joeflack4/CarePath/issues/10) |
| Logs | Agent logs hold case ids and tool names, no names or patient numbers. Removing them from the chat's logs is not done: [#15](https://github.com/joeflack4/CarePath/issues/15) |

**Wording.** The app says "synthetic data" and "not for clinical use". It never says it is HIPAA compliant, and never calls an agent's
explanation a diagnosis.

## API

Under `/agents`, for the admin only. Shapes are in [`frontend_chat/src/agents/types.ts`](../frontend_chat/src/agents/types.ts).

| Route | |
|---|---|
| `GET /agents/results` | Totals for each version, and each test case's results |
| `GET /agents/runs?version=&scenario=` | Recorded runs, without their steps |
| `GET /agents/runs/{id}` | One recorded run |
| `GET /agents/scenarios` | What a visitor can start |
| `GET /agents/controls`, `PUT /agents/controls` | This visitor's switches |
| `GET /agents/cases`, `GET /agents/cases/{id}` | This visitor's cases. 404 for another visitor's |
| `POST /agents/cases` | `{"scenario", "version"}`. Runs until the case ends or waits. 409 while paused, 429 over a limit |
| `POST /agents/cases/{id}/decision` | `{"action_id", "approve"}`. 409 if that action isn't waiting |

## Order of work

1. The model test and this design ([#68](https://github.com/joeflack4/CarePath/issues/68), [#69](https://github.com/joeflack4/CarePath/issues/69))
2. The clinic service agent, its console and the code for its storage ([#70](https://github.com/joeflack4/CarePath/issues/70) to [#72](https://github.com/joeflack4/CarePath/issues/72))
3. **Stop, and review with the owner**
4. The admin queue and patient inbox, which the others need
5. Lab review, then routing
6. The agent's tools as an MCP server ([#7](https://github.com/joeflack4/CarePath/issues/7)), comparing models ([#31](https://github.com/joeflack4/CarePath/issues/31)), OpenTelemetry ([#6](https://github.com/joeflack4/CarePath/issues/6)), and the Jev comparison ([#77](https://github.com/joeflack4/CarePath/issues/77))
