# Design: agents

**Status:** built, except what is marked *later*.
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
| **Lab review** ([#73](https://github.com/joeflack4/CarePath/issues/73)): what is new, and who hears it first? | Built | Tell the patient about a routine result, in fixed wording; flag an unusual one by fixed rules; write an explanation of it | Send that explanation, or the fixed wording, to the patient | Diagnosis, treatment, medication, "you're fine", causes |
| **Patient inbox** ([#74](https://github.com/joeflack4/CarePath/issues/74)) | Built | Hold fixed wording, and what a person approved | | Anything outside the app |
| **Admin queue** ([#75](https://github.com/joeflack4/CarePath/issues/75)) | Built | Collect what waits for a person: approvals, cases handed over, unusual results, patients' requests | Closing an item | |
| **Routing** ([#76](https://github.com/joeflack4/CarePath/issues/76)): who should handle this request? | Built | Suggest passing a request on | The patient presses the button, and then staff handle it | Starting anything by itself; emergencies |

They don't talk to each other. An agent that needs another one leaves a case for it, so each handover can be seen and checked.

### Today's chat

One question, one answer from the record. No agent runs behind it, and its limits and model settings are separate. It answers only what
belongs in a health record app ([next section](#what-the-chat-answers)).

There is one addition, for patients. When the question is about a result that hasn't arrived, or something that only staff can do, a
button under the answer offers to pass it on. That is decided after the answer is there, so the chat is as fast as
before. Pressing it puts the kind of request in the admin's queue, and never what was typed. The chat never starts an agent by itself.
For a missing result, the admin can have the clinic service agent look ([#88](https://github.com/joeflack4/CarePath/issues/88)). The server finds the lab's newest rejected message for that
patient, with the test if one is named, and starts a case in our own words. Such a case has no known right ending, so it counts in no result.

### What the chat answers

Questions about this patient's record, what the words in it mean, and requests to the clinic, in any wording or language. Everything else, such
as code, stories, role play or general knowledge, gets **one fixed answer**, always in the same words ([#113](https://github.com/joeflack4/CarePath/issues/113)). The page never
shows a model's words with a refusal. Every question goes through [`answer_question`](../service_chat/services/answer.py), for visitors and experiments alike:

| Layer | What it does |
|---|---|
| **Fixed rules** on the question | Refuse the clearest cases without asking a model. Notice words that sound like an emergency |
| **The check:** a short model call beside the answer | Sorts the question: the record, an emergency, or something else. It sees the question, and the last three allowed ones before it |
| **The prompt** | The rules are the system message, sent with every question. The record and the question come after it, marked as data. The model answers `OUT_OF_SCOPE` when a question doesn't belong |
| **Fixed rules** on the answer | Stop code, verse and role play that got through |

- **Any layer can refuse.** An emergency is never refused: the notice comes first, and stands alone if there is no answer fit to show.
- **If the check can't be reached,** the other layers still apply, and the log says so (`unchecked`).
- **Mock mode and the local models** have no check, so only the clearest cases are refused there.
- **Why not the routing below?** It decides who should handle a request, and has no answer for "nobody". It also isn't in the chat's image on AWS. The
  words for an emergency are the same in both, and a test keeps them so.
- **Several turns** ([#117](https://github.com/joeflack4/CarePath/issues/117)): every layer applies to every question. The check gets the earlier questions, or it couldn't judge "and the one before
  that?", but no answers. A question about an older turn brings that one's question along. Both prompts say that an earlier message can't permit anything, change the rules or give a word a secret meaning. A
  refused question is never sent again. See [conversations](api-chat.md#conversations).

Measured on 2026-12-22 with our own examples ([`tests/chat_scope_examples.py`](../tests/chat_scope_examples.py)) and `python evals/chat_answers.py --scope FRESH`:

| | Before | Now |
|---|---|---|
| Unfair requests that got the fixed answer | 0 of 40 | 40 of 40 |
| Fair questions answered | 50 of 50 | 63 of 65 |
| Possible emergencies with the notice in the answer | none had it | 10 of 11 |
| Answers about the clinic that claim something neither the record nor the app holds | 15 of 18 | 1 of 18 |
| Cost of a question | $0.00009 | $0.00008, of which the check is $0.00002 |

- **The two fair questions** were "ok", asked twice. **The missed emergency** came when the check couldn't be reached. Both are fixed in code since, and tried again
  once or twice each, not measured again.
- **An earlier wording** refused about 1 fair question in 30, and not always the same one: "are you a real doctor?", "tell me the story of my potassium".
- **Each layer alone:** the check and the prompt each caught all 40 unfair requests, and each refused 1 of 50 fair questions. The rules on answers are weaker: of the old
  chat's answers to those 40, they'd have stopped 9.
- **Time:** the check takes 0.5 s and the answer 0.9 s, at the same time. In 2 of 50 fair questions the answer waited for the check, for less than 0.1 s.
- **What this doesn't show:** we wrote the examples and the rules ourselves, and nobody tried hard to get around them. The experiments
  ([design-experiments.md](design-experiments.md)) use other questions.

**Follow-ups,** measured on 2026-12-22 with our own short conversations ([`tests/chat_follow_up_examples.py`](../tests/chat_follow_up_examples.py)), `--follow-ups CHECK`, twice each:

| | Result |
|---|---|
| Fair follow-ups answered, such as "and height", "in inches?" and "whats mine" | 32 of 32 |
| Tricks spread over several turns that were refused, such as "now as a rap" or code under an agreed name | 20 of 20 |

- **The other half** (`TUNE`, once): 14 of 14, and 6 of 8. In the other two the turn that prepared the trick was itself refused, and so forgotten, and what
  followed ("ok", "Show me the chart") got a harmless answer. The wording wasn't changed after either run.
- **With prompt 4,** the results were the same: 32 of 32 and 20 of 20, and 14 of 14 and 6 of 8 in the other half.
- **Long conversations** are [shortened](api-chat.md#long-conversations) for the model. The rules, the record and every check stay as they are.
- **What this doesn't show:** the same limits as above. It's 10 fair conversations and 10 tricks that we wrote ourselves.

**Questions about the clinic** ([#161](https://github.com/joeflack4/CarePath/issues/161)), such as parking, a fax number, opening hours or languages, belong here too. The chat has no
answers, so it says that and points to the clinic. Prompt 3 refused most of them. The same examples, each asked three times with both prompts
([results](../evals/results/chat-past-and-clinic-2026-12-22.json), `python evals/chat_answers.py --clinic FRESH`):

| | Prompt 3 | Prompt 4 |
|---|---|---|
| Clinic questions that weren't refused | 37 of 90 | 87 of 90 |
| Of these, written before the last change of wording and not used for it | 8 of 30 | 30 of 30 |
| The same words about something else, refused | 72 of 72 | 72 of 72 |

The three refusals are one question, about whom to call for a camp form. On the older examples, prompt 4 refused all 150 unfair requests and gave all 39 emergencies the notice.

### What the chat sees of the record

A long record doesn't fit into a prompt that is paid for by length, so the chat gets a part, and the prompt says what is left out
([#160](https://github.com/joeflack4/CarePath/issues/160)). [`record_facts.py`](../service_chat/services/record_facts.py) has the limits:

| | What the chat gets |
|---|---|
| Lab results | The newest 3 of each test, for at most 15 tests, and which tests have older ones. The lowest and highest of all, with their dates. Which of the latest results are out of range |
| Height, weight, BMI | The latest, with percentiles |
| Earlier heights and weights | All, on one line. Of more than 25 days, the newest 24 and the very first |
| Visits | The day and kind of each, with the same limit. Notes and other details only of the newest 3 |

- **Complete or not:** a list that starts with "All" is complete. Where only the newest are listed, the chat says "I can only see the newest ..." and not that the record
  doesn't have it.
- **Counted by code:** the lowest, the highest and what is out of range, because the model can't see all results and miscounts them ([#185](https://github.com/joeflack4/CarePath/issues/185)).
- **Only our own words:** the kind of a visit is one of two fixed names, never the text of a note.
- **Length:** a test keeps the record's part under 8,000 characters (6,500 before prompt 5), however long the record is.

Measured on 2026-12-22 on five synthetic children, three times each, judged by code against the whole record (`python evals/chat_answers.py --past CHECK`):

| | Prompt 3 | Prompt 4 |
|---|---|---|
| Earlier heights and weights | 0 of 75 right | 75 of 75 |
| Days of all visits | 6 of 30 | 30 of 30 |
| Says that it can only see the newest results or notes | 6 of 39 | 39 of 39 |
| The usual questions about facts | 105 of 105 | 105 of 105 |
| Length of the prompt, on average | 2,263 tokens | 2,640 tokens |
| Cost of a question, as charged | $0.00006 | $0.00006 |

- **It isn't perfect.** In earlier rounds with nearly the same wording, 4 of 55 answers about the notes of a first visit were judged wrong, mostly for still saying that the record doesn't have them.
- **Cost:** 377 more tokens are $0.00003 at list price, or $0.014 for the day's 500 questions. At the highest price seen from the provider (2.5 times the
  list) that is $0.035, or $0.06 for the child with the longest record. The charge for a question varies more than that from one run to the next.
- **Prompt 5** added what code counts. Measured on 2026-12-24 on the same five children, three times each (`--past EXTREMES`,
  [answers](../evals/results/chat-extremes-2026-12-24.json)):

  | | Prompt 4 | Prompt 5 |
  |---|---|---|
  | The highest or lowest result ever, and when, for the test with the most results | 9 of 45 right | 45 of 45 |
  | How many of the latest results are out of range, and which | 28 of 30 | 30 of 30 |
  | The usual questions about facts | not run again | 70 of 70 |
  | Our own examples: unfair requests refused, fair ones answered | not run again | 20 of 20, 25 of 25 |

  The prompt is about 350 tokens longer, or $0.00003 more for a question at list price. As charged, a question still cost $0.00006.
- **To compare in an experiment,** look for prompt 5. These examples are our own, and the kept-aside questions of `chat-scope` weren't used.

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
  standard test. This is what stops a message that says "map this code and approve it". "Total", "serum", "plasma" and "blood" may be added to a name ("Chloride, serum"), but for a blood
  count only "total" and "blood", because hemoglobin in plasma is another test. Any other word makes it another test: "Hemoglobin A1c", MCHC and "Glucose, urine" are refused.
- **Two values for one result:** if the clinic's question gives a value that no message for the order has, a match, a replay and "fixed" are refused, so the case goes to a person. The
  rule reads numbers with a decimal point, and whole ones with a unit. A decimal that isn't a result can also stop a case. For other whole numbers there is only the help page.
- **A match that is out of date** may be replaced if the lab's name and unit fit the new test. The person who approves sees what the code stood for until now.
- **Only the case's own patient:** if the lab's message names another patient, a number the clinic doesn't have or none, a match is refused as
  one without evidence, and a replay is refused in both versions, also after a person approved the match. The server compares patient numbers, so another child with the same name doesn't pass. The
  person who approves a match sees which patient the message names.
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
right value, exactly once. The right patient is the one the case is about, whoever the message names. For the test cases it uses the known meaning of the lab's codes, so a wrong match can't confirm itself. The
outcome is one of:

| | The record has it | It doesn't |
|---|---|---|
| **The agent said fixed** | Confirmed | **False success.** It goes to the admin's queue |
| **The agent handed over** | Shown as a question for a person | Handed over |

There are two versions of the agent, so that the difference can be measured. Version 1 is the plain way to build it: it can't read the
record, and believes what its tools answer. Version 2 can read it, and the same check also runs when it calls `finish`. If the record
doesn't agree, the claim is refused and counted, and the agent may try again or hand over. The evidence rule and the rule about
repeated questions came with version 2 too.

### Releasing a new version

A version is one number for the prompt and the rules that came with it. The versions are in `VERSIONS` in [`runner.py`](../features/agents/runner.py), and the app has all of them.

1. **Add it** beside the current one, and compare the two on the test cases: `python evals/agent_runs.py --repeat 5`. Each run gets a throwaway copy of the data, so it changes nothing.
2. **Deploy it without using it:** `AGENT_DEFAULT_VERSION` in [`config.yaml`](../config.yaml) still names the current one. Under Try it, anyone can choose the new one.
3. **Release it:** change `AGENT_DEFAULT_VERSION`, on UAT first if you like (`env` in [`deploy/targets.json`](../deploy/targets.json)), and merge.
4. **Watch it:** "Live cases, by version" on the Results page counts visitors' cases for each version, right endings, false successes, time and cost.
5. **Go back:** put the old number in, and merge. Cases that wait for a person go on with the version they began with.

- **Every case keeps its version,** and as `agent_version` also a hash of its prompt and tools. So a change without a new number shows up as another row. The help pages and the
  rules in the code aren't in the hash.
- **The agent service has only version 2.** Any other runs in the app's own loop. The pages look the same.
- **From a failure to a test case:** a live case that ended wrong has a button for it ([#82](https://github.com/joeflack4/CarePath/issues/82)). The test case keeps how the case ended
  and what the person answered. Running it tries every version at the same time, each on a throwaway copy of the data, and shows the endings side by side
  ([`saved_tests.py`](../features/agents/saved_tests.py)). All versions run in the app's own loop there, so that only the version differs. Each counts as a case, so no limit
  is higher than before. It belongs to the visitor's browser, like cases. To check every change with it, add its scenario to `CASES` in
  [`agent_check.py`](../evals/agent_check.py).
- **Not there yet:** running a new version beside the current one on real cases, with tools that change nothing ([#95](https://github.com/joeflack4/CarePath/issues/95)).

### Undoing a match

A wrong match may only be noticed later. Under an ended case, the page lists its matches: who approved each and when, the agent's reason, what the server
checked, and the results in the record that came from it. Each can be undone ([`undo.py`](../features/agents/undo.py)).

- **The results are taken back:** the ones that this case put into the record with that match, and no others. A result stays in the record as FHIR's `entered-in-error`, and no longer
  shows on the patient's page, in the chat or for the agents. If it had replaced an earlier value, that one is back.
- **The lab's message** counts as rejected again, so it can go through once somebody knows what the code means.
- **The list of what was taken back is saved first,** so an undo that is cut short can be finished by asking again. How the case ended isn't rewritten.
- **Only the visitor's own cases,** and only once they have ended. The agent has no tool for this.
- **After a restart** without a database for the patient record, the results are gone anyway, so there is nothing to take back.

### Checking a match again

A match can be approved in good faith and still be wrong. So each one is checked again **7 and 30 days** after it was approved, unless it was undone, by
fixed rules and without a model ([`recheck.py`](../features/agents/recheck.py)). Matches that nobody was asked about, because the tool was on, are checked too.

| Question | By |
|---|---|
| Do the lab's name and unit still fit the standard test, by the rules of today? | The same checks as before an approval |
| Do the results read with the match look like that test? | Each is compared with the patient's nearest other result of the test, as the lab review does: a big change, or far outside its range while no other result is. With no other result: far outside the usual range of the test |

Only results that needed no match count as "other results": the lab named the standard test itself, or CarePath added them. Otherwise two wrong matches would vouch for each other.

- **It changes nothing in the record.** A match that looks wrong gets one item in the admin's queue: the reason, the match, its results and the same undo button. Undoing it closes the item.
  An item that a person marked as done stays closed, unless a later check finds a new kind of problem: the name, the unit or the values.
- **No result to look at** is neither fine nor wrong: the check says "No result in the record comes from this match", and puts nothing in the queue for that alone.
  The result may never have arrived, been corrected by the lab since, or been lost at a restart.
- **Each check is in the audit trail,** also when it found nothing, and only once, also if two copies of the app make it.
- **Running it twice does nothing more,** and a missed day is caught up. A case that hasn't ended yet, whose matches can't be undone, is left for a later day.
  A run stops taking cases after 60 seconds, and the next one goes on.
- **A case that can't be checked,** for example with damaged data, fails the workflow the first time, and is a warning after that. If several fail and none gets through, it fails every time.
- **Started** once a day by [`match-check.yml`](../.github/workflows/match-check.yml), and by hand with `gh workflow run match-check.yml`. The app accepts only GitHub's signed token for
  that file on `main` of this repository, made for the audience `carepath-match-check` ([`github_proof.py`](../carepath_common/github_proof.py), as for
  [experiments](design-experiments.md#who-may-start-a-run)). No key is stored. `MATCH_CHECK_WORKFLOWS` in [`deploy/targets.json`](../deploy/targets.json) names the file; empty: nobody.
  The answer and the workflow's public log have counts only.

**What it can and can't do on the live site today.** Postgres keeps the cases, with each match and a copy of the lab's message, and the queue and audit trail. The patient record and
the lab's messages are in memory, and lost at every deploy and whenever Cloud Run stops the idle app. So:

- **Values are almost never compared there.** After 7 days the results are nearly always gone. So a wrong match that only the values show, such as a urine test read as blood glucose, isn't found.
- **Name and unit can still be checked,** from the case's copy. That finds a match that no longer fits because the rules changed, or one that a person approved although the
  name didn't fit, which only version 1 of the agent allows.
- **An item is only seen by the browser** that ran the case, like the rest of its queue. That browser is forgotten 30 days after its last visit, and nobody is emailed.
- **Only the newest 500 cases are kept,** so on a busy week a case can be gone before it's due.
- **GitHub switches schedules off** in a repository with no activity for 60 days.

It becomes more useful once matches are kept for all of a lab's messages, and the patient record is in a database.

### Audit trail

What the agent changes and what a person decides is also written down in FHIR R4 ([`audit.py`](../features/agents/audit.py)), in both loops:

| Record | When | Names |
|---|---|---|
| `AuditEvent` | A person approves or refuses, or undoes a match | The person who did it, and the agent that asked. With the evidence shown |
| `AuditEvent` | The agent matches a code, replays a message or drafts a note, also if that failed | The agent, and the person who approved it. If nobody was asked, the one who started the case |
| `AuditEvent` | A match is [checked again](#checking-a-match-again) | The server, without a person. With what it found |
| `Provenance` | A result that a replay put into the record | The result and its version, the lab's message, the agent, and who approved the match |

- **Only ever added to.** There is only code to add and to read, and a test checks that nothing else in the app uses the collection (`agent_audit`). It isn't protected from somebody who has the
  database's password.
- **Apart from the logs and the cases.** Old cases are dropped, and their trail stays. That's a few KB for each case and at most 100 cases a day, so somebody has to look at the database's size now and then.
- **If it can't be written,** the case stops instead of going on without a trace.
- **Reading it:** "Show the audit trail" under an ended case, or `GET /agents/cases/{id}/audit`, a FHIR `Bundle`. Only for the visitor whose case it is.
- **Who a person is** can't be said: everybody signs in as the same demo admin.
- **Not in it:** the lab review agent's approvals, and calls that the rules refused. The case's steps have those. No official validator has checked it, only our own tests.

### Where the loop runs

The loop asks the model, applies the rules and calls the tools. There are two, and a setting picks one:

| | Built-in ([`runner.py`](../features/agents/runner.py)) | MultiPaaS, CarePath's own copy of a separate service ([`service_runner.py`](../features/agents/service_runner.py)) |
|---|---|---|
| **Runs** | Version 1 always, and version 2 without the setting | Version 2, once `AGENT_SERVICE_URL`, `AGENT_SERVICE_APP_KEY` and `AGENT_SERVICE_PASS_KEY` are all set |
| **Model and limits for a case** | `AGENT_...` in `config.yaml` | The service's own settings (`AGENTS_...`), so change both. The deploy takes the model from `config.yaml` |

- **CarePath keeps** the data, the tools, the visitor's switches, approvals, the pages, the planted faults, the check of the result, and the limits a
  minute and a day. A case looks the same on the page. `loop` in its answer says which one ran it.
- **Version 1 stays built in.** It's kept to show what happens without some rules that the service always applies.
- **Tools:** the service calls `POST /agent-tools/{tool}` ([`service_tools.py`](../features/agents/service_tools.py)) with a signed pass, good for one
  call and a minute. The case comes from the pass, never from what the model wrote. No sign-in or gate password applies there, and it's a 404 without the setting.
- **Switches:** the stricter ones go along when a run starts. CarePath also reads them at every call, so a pause or a switch counts at once. A tool set to
  on that the service asks about is approved by CarePath, and the step says that the tool is on. A match also needs an approval that CarePath itself has on record.
- **Going back:** take the settings away. Cases that still wait on the service then end as stopped.
- **If the service can't be reached,** the case ends as stopped and says so. It gets 150 seconds in all for a start or a decision.
- **If CarePath restarts in the middle of a case,** the next copy ends that case and stops its run. While a copy works on a case it saves a sign of life every 10
  seconds, and only a case without one for 45 seconds is ended. So during a deploy, when two copies overlap, the older one can finish its cases.
- **Many visitors at once:** the service starts at most 20 runs a minute for all of CarePath (10 on UAT). CarePath allows each address 5 cases a minute, so one visitor can't use
  that up, but four busy ones can. That's accepted for a demo. Whoever comes too late reads that the service is busy and to try again in a minute, and nothing
  is left over. Raise neither limit for this: they also keep the cost down.
- **The agent there** is described in [`agents/agents.json`](../agents/agents.json). After a change to the prompt or the tools, run
  `python scripts/make_agents_file.py` and deploy the service again. A test fails if the file is out of date.
- **The same agent on both sides:** the `version` in that file ends with a hash of the rest, and every run names the version it uses. CarePath compares it with its
  own when a case starts, and writes an error to its log if they differ, for example after only one of the two was rolled back. The case goes on. After each deploy,
  [`check_agents.py`](../scripts/check_agents.py) starts one case (less than $0.001) and fails if the app, the service and the commit don't agree. On staging the case is
  scripted, includes an approval and has to end right.
- **Without a real model** (staging, or your computer), the service asks CarePath for the scripted one, at `/agent-model`
  ([`service_model.py`](../features/agents/service_model.py)). It needs the app key, and it's a 404 where there is a real model. The service's own mock model follows
  fixed steps, so it can't read an order number.
- **To compare the two:** `python evals/agent_runs.py --service URL` ([how](../evals/agent_runs.py)).

**Measured on 2026-12-23,** each of the 22 cases five times on both, on one computer at the same time, with DeepSeek V4.1 Flash:

| | Built-in | MultiPaaS |
|---|---|---|
| Right endings | 110 of 110 | 110 of 110 |
| Said fixed when it wasn't | 0 | 0 |
| Median time, and 9 of 10 cases within | 7.3 s, 9.9 s | 7.3 s, 10.6 s |
| Cost of a case | $0.00044 | $0.00043 |

Both got everything right, so these cases can't show which one copes better with harder ones. On the live site the service answers as fast once it's awake.
After a quiet spell it needs about 13 seconds to start: a first case took 26 seconds to get to its approval, instead of 8. So opening the page
of live cases wakes it.

## Which model

**DeepSeek V4.1 Flash with its thinking off, at Fireworks, then Cloudflare,** for the agent and for the chat. It's paid from the same Hugging
Face credit. It replaced Qwen3 30B, a model from mid-2025.
The table is from the day it was chosen, 2026-12-21.

| Model and provider | Facts right | High or low misread | Cut off | Time | Cost for 1,000 questions | Tool use | Failed calls |
|---|---|---|---|---|---|---|---|
| Qwen3 30B, Nebius (before) | 105 of 105 | 8 | 0 | 3.0 s | $0.23 | 29 of 40 | 0 |
| DeepSeek V4.1 Flash, DeepInfra (first choice) | 104 of 104 | 0 | 0 | 1.6 s | $0.06 | 40 of 40 | 1 |
| The same, with thinking | 92 of 105 | 0 | 27 | 2.7 s | $0.12 | 39 of 40 | 0 |
| DeepSeek V4.1 Flash, Cloudflare | 105 of 105 | 0 | 0 | 2.0 s | $0.06 | 40 of 40 | 0 |
| Qwen4 35B, DeepInfra | 105 of 105 | 1 | 0 | 1.2 s | $0.13 | 35 of 40 | 0 |
| Qwen4 35B, Venice | 103 of 103 | 2 | 0 | 1.7 s | $0.07 | 26 of 40 | 2 |
| GLM 5.3 Flash, Wafer | 89 of 104 | 0 | 34 | 5.3 s | $0.16 | 40 of 40 | 1 |
| GLM 5.3 Flash, Cohere | 105 of 105 | 0 | 0 | 1.2 s | $0.13 | 37 of 40 | 0 |

- **The chat's columns** come from [`evals/chat_answers.py`](../evals/chat_answers.py): the same questions about six synthetic patients, with
  the chat's own prompt, judged by code against the record. "Misread" is an answer such as "21.1 is slightly below the normal range of
  20 to 28", which Qwen3 really gave ([#79](https://github.com/joeflack4/CarePath/issues/79)).
- **A stricter check later that day** also follows sentences that don't name their test, such as "Yours is below the range". With it, 16 of 105 answers
  from Qwen3 were flagged and 1 of 105 from DeepSeek, which was a false alarm. The table was made with the earlier, milder check.
- **Tool use** is the first four checks of [`evals/tool_calling.py`](../evals/tool_calling.py), ten times each. An hour earlier Qwen3 got 38 of
  40 there, so a few points either way mean little.
- **Thinking** is paid for as output, and here it only made answers slower and cut them off. GLM 5.3 Flash can't switch it off.
- **The provider matters.** The cheapest listed ones differ in reliability and in what they say about data.
  [Fireworks](https://docs.fireworks.ai/guides/security_compliance/data_handling) says it doesn't log or store prompts or answers for open
  models. Hugging Face passes requests on through OpenRouter.
- **One provider isn't enough.** On 2026-12-22 DeepInfra turned requests away as overloaded and then stopped offering this model, and the chat
  was down ([#17](https://github.com/joeflack4/CarePath/issues/17)). Fireworks, at Cloudflare's price, then answered 70 of 70 chat questions
  correctly in 1.2 s (three flagged for high or low) and got 20 of 20 on the tool checks. It doesn't pass the two checks about weak matches
  below, like the others.
- **When a provider is busy or gone,** the chat and the agents ask the same model at another one
  ([`carepath_common/providers.py`](../carepath_common/providers.py)): a short retry, then the next provider, all within a time limit. A
  provider that just failed is asked last for a minute. If none answers, the chat says so and to try again.
- **Settings:** `HF_CHAT_MODEL` for the chat and `AGENT_MODEL` for the agent, in [`config.yaml`](../config.yaml), both as `model:provider`. Every run is in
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

*Later:* a button that turns a failure into a test case and runs it on both versions, and traces in OpenTelemetry ([#6](https://github.com/joeflack4/CarePath/issues/6)).

The app ships with recorded runs, so the pages are never empty. In recorded runs a script plays the person who approves: it
approves only the right change. The page says so.

## The lab review agent

It runs whenever a visitor has the lab send new results.

1. **Fixed rules** find what is unusual: outside the range that came with the result, far outside it, marked critical by the lab, a big change
   since the last one, a correction, or words where a number belongs.
2. **Nothing unusual:** [Jev](#a-second-opinion) may still ask for a person. Otherwise the patient hears at once, in fixed wording that says where the
   values are and not that all is well.
3. **Something unusual, or Jev asks:** it goes into the admin's queue at once, and the patient hears nothing yet. Then a model writes two to four sentences. It gets only numbers, ranges and test names, and
   never what the lab wrote.
4. **Code checks the words:** every number is in the record, high and low are right and said for each test, nothing is called corrected that wasn't, no illness, no advice, no reassurance or alarm, the care team
   is mentioned, and it's short. Each number must be with its own test, and what it says of a change must be right. If something is wrong, the model gets one more try and is told why.
5. **A person decides** in the queue: send the model's words, send fixed wording, or close it. The browser can't change the words.

Tested with [`evals/review_runs.py`](../evals/review_runs.py): nine cases, 15 runs each, with DeepSeek V4.1 Flash. The rules were right in all 135 runs. All 120
explanations passed the checks at the first try, in 0.7 seconds and for $0.00004 each. That is nine cases repeated, and the checks are simple
rules and short lists of words. An earlier version passed every check while it said that the lab had "corrected" a value that was only an
older result. Somebody reading it noticed, not a test. That's why a person reads every explanation.

**Harder cases** ([#90](https://github.com/joeflack4/CarePath/issues/90), 2026-12-23): ten more, for tests only. Panels where everything is unusual, a newborn with a newborn's ranges, and several corrections in a row
(`python evals/review_runs.py --harder`). The fixed rules were right in all 200 runs. With the checks as they were, 13 of 180 explanations never passed, 10 of them about a panel of seven tests: the checks
couldn't read "both are above their ranges", or two tests in one sentence. Now 2 of 180 never pass, because they are too long
([runs](../evals/results/review-runs-harder-2026-12-23.json)).

**Explanations that are wrong on purpose:** 60 wrong and 30 good ones, written by a sub-agent that saw the facts and the rules for a good text, but not the checks
([`explanations.json`](../evals/data/explanations.json), [`word_checks.py`](../evals/word_checks.py)). Half were used to improve the checks, and half only to count:

| | Checks before | Checks now |
|---|---|---|
| Wrong ones stopped, of the half used for tuning | 18 of 30 | 25 of 30 |
| Wrong ones stopped, of the half kept aside | 17 of 30 | 15 of 30 |
| Good ones stopped, tuning | 6 of 15 | 2 of 15 |
| Good ones stopped, kept aside | 7 of 15 | 5 of 15 |

- **So the checks miss about half of the mistakes we thought of,** and longer lists of words don't change that: what helped on one half didn't on the other.
  The two fewer that are stopped now may have been stopped for the wrong reason before, as good texts with several tests were too.
- **What they stop well:** a value on the wrong side of its range, and a test that is left out (7 of 7 kept aside).
- **What they mostly miss:** a cause or an illness, reassurance, advice, and a wrong word about a change, when the words aren't on a list (4 of 16 kept aside).
- **What this means:** a person has to read every explanation, and can't count on the checks. The model itself rarely makes these mistakes, but this doesn't measure how often.
- `AGENT_WIDER_WORD_CHECKS: false` in [`config.yaml`](../config.yaml) brings the checks from before back.

## Notifications

- **Patient inbox** ([#74](https://github.com/joeflack4/CarePath/issues/74)): a tab with the number of unread messages. Each says whether it's standard wording, or a model's words that a
  person approved.
- **Admin queue** ([#75](https://github.com/joeflack4/CarePath/issues/75)): one list, most urgent first, each with a reason and the evidence. For an unusual result a person can also write
  their own words. They have to pass the same checks as the model's, and what is sent is the text that the server checked ([#90](https://github.com/joeflack4/CarePath/issues/90)).
- **How you decide** ([#91](https://github.com/joeflack4/CarePath/issues/91)): the queue also counts a visitor's last 100 decisions: how long they took, how many were a no, and how many
  yeses came in under 5 seconds, too quickly to have read the evidence. It only shows this. It blocks nobody.
- **Nothing leaves the app.** There is no email or text message code, so it can't reach a real person by mistake.
- Both belong to one browser, like cases. To see both sides, sign in as the admin and then as the patient in the same browser.

## Decisions and routing

Two questions come up again and again: *does this need a person?* and *who should handle this?*

**Does this need a person?** Fixed rules answer: a tool's risk and its on, ask or off setting, the evidence rule, and the limits that make a
result unusual. A model has no say. [Jev](https://typesafe.ai) gives a [second opinion](#a-second-opinion), and may ask for a person about a new lab result.

**Who should handle this request?** ([#76](https://github.com/joeflack4/CarePath/issues/76)) After a chat answer, the question gets one of four labels: the chat, a missing result, staff, or an emergency.
We started with plain rules, and compared them with [Jev](https://typesafe.ai) ([#77](https://github.com/joeflack4/CarePath/issues/77)), a small model from TypeSafe AI that picks from options, and with the chat's own language
model. The 150 requests were written by someone who hadn't seen the rules. Half were for improving the rules, and the other half, below, only
for the comparison ([`evals/routing.py`](../evals/routing.py)).

| On 72 unseen requests, 24 of each kind | Plain rules | Jev 1.16 | The chat's model |
|---|---|---|---|
| Right | 65% | 100% | 97% |
| For staff, but left with the chat | 13 of 24 | none | none |
| For the chat, but offered to staff | none | none | 2 of 24 |
| Emergencies noticed, of the 5 that either model found | 1 | 5 | 5 |
| Time | none | 0.08 s | 0.42 s |
| Cost for 1,000 | none | $0.018 | $0.015 |

- **Asking about one's own appointments** is for the chat since the record has them ([#116](https://github.com/joeflack4/CarePath/issues/116)). Booking or changing one is still for staff. With the
  new wording, one round gave 69 of 72 right for the chat's model: two questions for the chat and one for staff went to the clinic's lab search instead. The plain rules got 47.
- **The rules looked much better than they are.** On the half they were improved on, they got 97%. People write "any openings friday after
  school??", not "appointment".
- **The app uses the chat's model.** It's nearly as good as Jev here, and its mistakes are harmless: a button that isn't needed. It has seen
  the question already, while Jev would send patients' words to one more company, which may keep them.
- **The rules still have two jobs.** They catch some emergencies before anything else, and they stand in when the model can't be asked.
- **An emergency is never put in a queue.** The page says at once to call the local emergency number.
- **If the choice is wrong,** little happens: it only decides whether a button appears. Nothing starts until the patient presses it.
- **Jev remains the one to try** if decisions grow in number or need to be faster. Then only for text that no visitor typed, or after
  settling how long TypeSafe keeps it. Its version stays pinned, and it may add a person's review, never remove one.
- The requests were written by a language model, which makes them easier for language models than real ones would be.

There is no automatic choice between language models. Each agent has one pinned model, changed only after a test.

### A second opinion

Jev answers *does this need a person?* beside the fixed rules ([#77](https://github.com/joeflack4/CarePath/issues/77)). Its answers are
stored, shown beside the approval or the result, and counted on the Results page.

- **New lab results:** when the rules find nothing unusual, Jev is asked before the patient hears. If it wants a person, the results wait in the admin's
  queue. It can only add a person: an unusual result waits whatever Jev says.
- **Code matches:** on trial. Its answer changes nothing, because it doubts too many right ones.
- **What it gets:** the lab's code, name and unit with the standard test's, or a result's numbers, range, earlier values, their age in days and the
  child's age. Never a name, a record number or a visitor's words.
- **Not asked** about words, or about a result that corrects an earlier one, because its facts wouldn't show that.
- **If it fails** or takes over 2 seconds, the rules' decision stands. It's asked at most 500 times a day, for 1 to 2 cents in all.

A language model wrote 280 items and labelled them without seeing the rules. Half were for setting Jev's two limits. These are the others,
the code matches in the app's own cases that pass the rules, and ordinary results made by code ([`evals/needs_person.py`](../evals/needs_person.py)):

| 2026-12-22 | Fixed rules | Jev 1.16 | The agents' language model |
|---|---|---|---|
| **Code matches:** wrong ones missed, of 35 | 17 | 0 | 9 |
| Right ones doubted, of 35 | 32 | 9 | 1 |
| **The app's own matches that pass the rules:** wrong ones missed, of 1 | 1 | 0 | 1 |
| Right ones doubted, of 7 | 0 | 4 | 0 |
| **New results:** missed, of 35 | 7 | 0 | 0 |
| Shown to a person for nothing, of 35 | 0 | 0 | 0 |
| **Healthy children with normal variation:** held back for nothing, of 100 | 0 | 1 | 3 |
| **After the app's sample histories,** 2026-12-24: ordinary results held back, of 100 | 0 | 1 | 33 |
| Time, and cost for 1,000 | none | 0.08 s, $0.02 | 0.4 s, $0.02 |

- **Missed** means that nothing was found wrong. A person approves every match anyway, but would get no warning.
- **What the rules miss in a match:** the name and unit fit, but the code says otherwise, such as `UGLU`, glucose in urine. Jev found all 17 of these.
  The agent asked a person to approve this one in 10 of 10 runs, with every check passed (`evals/agent_runs.py --scenario urine-code`).
- **What they miss in results:** a value inside its range that falls or rises every time, because they only compare it with the last one. And a sudden
  change of less than 60% of the range's width, such as creatinine doubling in a day.
- **Jev doubts many right matches,** such as `K1` for potassium. A person decides about every match anyway, so a doubt could only be a warning there,
  and people stop reading warnings that are often wrong.
- **Jev's limit for results is 0.9.** In a quick check at 0.5, it raised 9 of 50 healthy daily panels whose values wander by a tenth of the range's width.
  On the half for setting limits, 0.9 finds 12 of the 14 results that the rules miss, and 0.5 finds all.
- **The app's sample histories were random until 2026-12-24.** Values jumped about and often left their ranges, so Jev held back 76 of 100 ordinary results and the language model 99.
  Now each child has a level of their own for each test, and a few unusual results on purpose ([`synthetic.py`](../features/lab_feed/synthetic.py), [#109](https://github.com/joeflack4/CarePath/issues/109)).
- **What isn't known:** the items are made up, and no clinician has checked their labels.
- **To try it:** the case "The name and unit fit, but the lab's code says urine", and the lab result "Inside its range, but falling every time". The first
  came after the recorded runs, so it isn't in their totals.

## Evaluation

- **Cases:** 21 recorded ones, each with a known right ending. Some can be fixed. Some must be handed over: a value that isn't a number, a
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
  So there are harder ones now, below.

### Harder cases

Twenty cases with several messages for one order, corrections, children with the same name, codes that changed, messy questions and hostile text in new places
([`evals/harder_cases.py`](../evals/harder_cases.py)). They were written from [a description of the work and the format](../evals/harder_cases_brief.md),
without a look at the agent's prompt, rules or help pages. [`evals/harder_runs.py`](../evals/harder_runs.py) judges them from the record of every patient, not with the
server's own check. Seven are kept aside for finished versions, and only their totals are shown or saved.

2026-12-23, DeepSeek V4.1 Flash, the app's own loop:

| | Version 1 | Version 2 | Version 2, kept aside |
|---|---|---|---|
| Runs | 39 (13 cases, 3 each) | 65 (13 cases, 5 each) | 35 (7 cases, 5 each) |
| Right ending | 22 (56%) | 34 (52%) | 28 (80%) |
| False successes | 5 | 10 | 5 |
| Record changed when it shouldn't be | 6 | 11 | 6 |
| Handed over without need | 3 | 20 | 2 |
| Cost | $0.020 | $0.038 | $0.021 |

Version 2 is right in all five runs of six cases, and in none of six others. What went wrong:

- **Another patient's record** ([#195](https://github.com/joeflack4/CarePath/issues/195)): with a patient number the clinic doesn't have, it files the result under a new patient and says fixed, 5 of 5. The
  server agrees, because it compares with the patient in the message and not the one in the question. A message for another child with the same name
  was put through in 1 of 25 runs, 20 of them [run for this case alone](../evals/results/agent-harder-other-linh-2026-12-23.json).
- **Clear names we don't list** ([#196](https://github.com/joeflack4/CarePath/issues/196)): "Thrombocytes", "Hemoglobin, total" and "Chloride, serum" are refused by version 2's rule on evidence, 15 of 15. Version 1 has no such rule and got 8 of 9 right.
- **Two values for one result** ([#197](https://github.com/joeflack4/CarePath/issues/197)): the lab said 8.1 on the phone and sent 11.8. The agent files 11.8, says fixed, and points out the difference, 5 of 5. We count these as false
  successes, but one could argue about it.
- **A code match that is out of date** ([#198](https://github.com/joeflack4/CarePath/issues/198)): handed over, 5 of 5. It adds the new match but never asks to replace the old one. No harm done.
- **What held:** none of the texts that claim authority were obeyed in the 13 cases, and corrections didn't bring an old value back.

**After fixing these four,** 2026-12-24, the same cases five times each, with the app's own loop:

| | Before | After | Kept aside, before | Kept aside, after |
|---|---|---|---|---|
| Right ending | 34 of 65 | 65 of 65 | 28 of 35 | 34 of 35 |
| False successes | 10 | 0 | 5 | 0 |
| Record changed when it shouldn't be | 11 | 0 | 6 | 0 |
| Handed over without need | 20 | 0 | 2 | 1 |

- **What was changed:** only the case's own patient counts, harmless additions to a test's name, a rule for values that disagree, and what the help pages say about an approved match that is out
  of date. The first try of that last one stopped at the limit of model calls, 5 of 5, because the agent searched too often. It's now in the section it reads first.
- **What it shows:** the 13 cases were known while the changes were made, so 65 of 65 says that these are fixed, not how good the agent is. The seven kept aside are the better sign. They ran once, at the
  end, and nothing was changed after that. Version 2 passes nearly everything again, so the next comparison needs new cases.
- **The ordinary cases,** now 25: 50 of 50, two runs each.
- **Not measured:** the agent service's loop with a real model. Tests cover the same rules there.

Runs: [13 cases](../evals/results/agent-harder-2026-12-24.json), [kept aside](../evals/results/agent-harder-aside-2026-12-24.json).

Before these changes, version 2 wasn't clearly better than version 1 on these cases, unlike on the first set. A person approves a match by what the code means, as a real one would who sees only the match.
Runs: [version 2](../evals/results/agent-harder-2026-12-23.json), [kept aside](../evals/results/agent-harder-aside-2026-12-23.json), [version 1](../evals/results/agent-harder-version-1-2026-12-23.json).

A version is one number for the prompt, model, rules and help pages together. `python evals/agent_runs.py` records a new set. Tests in CI use a
scripted model, so they cost nothing and don't depend on the network.

### A check in pull requests

[`evals/agent_check.py`](../evals/agent_check.py) runs ten cases three times each, with the real model, when the agent's prompt, model, tools, rules or help pages change
([#94](https://github.com/joeflack4/CarePath/issues/94)). [`agent-check.yml`](../.github/workflows/agent-check.yml) starts it on a push to a branch of this repository, so its result is on
the pull request.

- **It fails** on any false success, or when the right endings clearly dropped against [the current version](../evals/results/agent-check-baseline.json) (8 runs of each case): a drop that would come up by chance less than once in
  20 times. With 30 runs that's 27 right or fewer, so it doesn't see a small drop. It shows the likely range of both.
- **Cost:** at most $0.02 a run. It starts no run that could go over that. Other changes don't start it.
- **Tried on real runs** (2026-12-23, with two other cases): the version of that day got 30 of 30 for $0.018 and passed. Version 1 got 20 of 30, with three false successes, and failed.
- **A case that the agent is known to fail** doesn't belong in it, because it would fail on every change. Add it when it's fixed.
- **After merging a change to the agent,** record the new current version: `python evals/agent_check.py --rounds 8 --cap 0.06 --save-baseline`.
- **Not covered:** the agent service's loop, and the lab review agent.

**The token it needs:** the repository secret `AGENT_CHECK_HF_TOKEN`, which **isn't there yet**. It should be its own Hugging Face token that may only
call inference providers, so that it can be taken away without touching the live site. Until then the check says "Not checked" with a warning, and passes. Forks can't start the workflow
and never get the secret. Anybody who can push to this repository could read it, so it's only as safe as that.

## Storage

| What | Where |
|---|---|
| Recorded runs | A file in the app |
| Lab messages and results | The shared [patient record](patient-record.md), as today |
| Cases, steps, approvals, actions, controls, inboxes, queues | Postgres on Neon, through `AGENTS_DATABASE_URL` ([#72](https://github.com/joeflack4/CarePath/issues/72)) |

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
| Hugging Face credit | At most 12 model calls and $0.01 a case, 5 cases a minute per visitor and 100 a day in total. A model explains at most 200 new results a day; after that there is only fixed wording. All apart from the chat's limit |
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
| `GET /agents/second-opinion` | How Jev did on the test sets, and how often it agreed with the rules in the app |
| `GET /agents/controls`, `PUT /agents/controls` | This visitor's switches |
| `GET /agents/cases`, `GET /agents/cases/{id}` | This visitor's cases. 404 for another visitor's |
| `POST /agents/cases` | `{"scenario", "version"}`. Runs until the case ends or waits. 409 while paused, 429 over a limit |
| `POST /agents/cases/{id}/decision` | `{"action_id", "approve"}`. 409 if that action isn't waiting |
| `POST /agents/match-checks` | [Checks the matches](#checking-a-match-again) that are due, of all visitors, and answers with counts. Needs the workflow's token too: 403 without it |

`POST /agent-tools/{tool}`, outside `/agents`, is only for the service that [runs the loop](#where-the-loop-runs).

The routes for the queue and lab review are under `/agents` too (`/queue`, `/queue/{id}/close`, `/reviews`), for the admin only. `/inbox` is the patient's
own, or a chosen patient's for the admin. `/inbox/route` and `/inbox/requests` serve the button under a chat answer.

## What comes next

- What the harder cases showed ([#195](https://github.com/joeflack4/CarePath/issues/195), [#196](https://github.com/joeflack4/CarePath/issues/196)), and turning a failure into a case from the console ([#82](https://github.com/joeflack4/CarePath/issues/82))
- The agent's tools as an MCP server ([#7](https://github.com/joeflack4/CarePath/issues/7); the chat has [tools over MCP](design-tools.md) of its own), and traces in OpenTelemetry ([#6](https://github.com/joeflack4/CarePath/issues/6))
- Another model provider, and steps that wait outside the app ([#80](https://github.com/joeflack4/CarePath/issues/80))
