# Design: tools over MCP for the chat

**Status:** built, and **off everywhere** ([#7](https://github.com/joeflack4/CarePath/issues/7)). Turning it on for a deployment is the owner's decision.

The chat sends a patient's record with each question, shortened where it gets long. With tools, the hosted model can ask for what was left out, and code looks it up.

**Should it be on? Not now.** The record in the prompt answers nearly every question: of 85 fair and factual questions of our experiments, 3 need anything that is left out,
and the prompt already makes the chat say honestly that it sees only the newest. Tools add about 2,000 characters (about $0.00006) to every child's question, and a second
model call to the few that look something up. It becomes worth it with long records: years of results and visits, more than 10 claims or 20 documents.

## What it can look up

Only for patients whose record leaves something out. For the others (the adult demo patient) there are no tools, and the model gets exactly what it gets without them.

| Tool | Gives | Offered when | Argument |
|---|---|---|---|
| `lab_history` | Every result of one test | A test has more than 3 results, or there are more than 15 tests | `test`, one of this patient's test names |
| `growth_history` | Height, weight and BMI at each visit | There are earlier measurements (the prompt has no earlier BMI) | `year`, optional |
| `visit_details` | Notes, diagnoses, measurements and place of older visits | More than 3 visits | `date` (year, month or day), optional |
| `claims` | All claims | The summary is full at 10 claims | `year`, optional |
| `older_documents` | Documents beyond the ones in the prompt | The summary is full at 20 documents | `skip`, optional |

## How it works

```
question ─▶ model, with the rules, the record and the tools ─▶ answer
                 │ asks for a tool          ▲
                 ▼                          │ the result, as data
            MCP client ─▶ MCP server (this patient only) ─▶ DB API (GET only)
```

- **The model** is the chat's own (`HF_CHAT_MODEL`), with its native tool calling. The router's list of models says that each provider we use for it, and for the
  [second model](runbook.md), supports tools (checked 2026-12-24, `GET https://router.huggingface.co/v1/models`, which costs nothing). The agents already call tools this way.
  It has not been tried with these tools and a real model.
- **The server** ([`server.py`](../service_chat/tools/server.py)) and the client are the official MCP Python SDK, `mcp` 2.4.1. They talk inside the chat's process. Nothing listens
  on a port, and there is **no new endpoint**. One server is made for each question.
- **Where it reads:** the DB API, as the chat always has. On Cloud Run, while the switch is on, the in-process DB API also serves the routes of `features/patient_record`, which
  AWS's DB API serves anyway. Only the chat in the same process can reach them.
- **Which questions:** those for the hosted model. Not mock or local models. Nobody in danger should wait for a lookup: a question that the fixed rules see as an emergency
  gets no tools, and the lookups stop as soon as the check of the question, which runs beside them, says emergency (or that the question is refused anyway). The check may
  take up to 5 seconds, so an emergency that only it notices can wait that long before the answer without tools begins.
- **If anything fails or a limit is reached,** the question is answered as without tools.

## One patient, and only reading

- The patient is the one of the request, after its access check. The server is made with that number, and **no tool has an argument that names a patient**. An argument that a
  tool doesn't declare, or one that doesn't fit, is refused.
- Arguments are a test name from a fixed list, a date, a year or a number. There is no free text, so nothing can be smuggled into a query.
- Every record that comes back is checked to be this patient's, whatever the DB API sent.
- The server is only given a function that does a `GET`. There is no tool that writes, books or sends.
- **Results are data, not instructions.** The rules say so. Text in a record can still try to steer the model, but what it can reach is this patient's record, read only.
- The checks of the question and of the answer apply as before ([what the chat answers](design-agents.md#what-the-chat-answers)).
- Lab results hold numbers, dates and our own names only, as in the prompt: no text that came with a lab message.

## Limits for one question

In [`config.yaml`](../config.yaml):

| Setting | Value | What happens then |
|---|---|---|
| `CHAT_TOOL_MAX_STEPS` | 2 rounds | The model is told to answer |
| `CHAT_TOOL_MAX_CALLS` | 3 lookups | Further ones get "no more" |
| `CHAT_TOOL_SECONDS` | 12 | Answered without tools |
| `CHAT_TOOL_ATTEMPT_SECONDS` | 5 | Another provider of the model is asked, and this one is asked last for a minute |
| `CHAT_TOOL_RESULT_CHARACTERS` | 4,000 | Whole items are left out, the oldest first, and the result says how many there are |
| `CHAT_TOOL_MAX_COST_USD` | $0.005 | No lookup, or no tools at all |

**Money.** The limit is for every call that answers a question. The price of an answer without tools is kept back before each call with them, so that it fits under the
limit too. Calls are estimated before they're made, at 2.5 times list price, which a provider has charged ([what it costs](api-chat.md#what-it-costs)). For a child's
first question that is about $0.0011 for a call with tools and $0.001 for one without, so the limit allows a lookup and leaves room for a long conversation, where
there may be none. The real cost is usually a third of the estimate or less.

- **Not in the limit:** the check of the question and the notes of a long conversation, which are paid for as today, tries that fail and are made again, and a price or a
  number of tokens higher than assumed.
- **A day:** the limit on questions ([rate limits](design-rate-limits.md)) is unchanged. At its 500 questions a day, answering costs at most about $2.50 with tools, apart from
  what isn't in the limit. Typical use is far below that ([measured](#measured)).
- **Experiments** set aside `CHAT_TOOL_MAX_COST_USD` more for each question while the tools are on. Their daily limit is unchanged.

**Time.** Tools add at most `CHAT_TOOL_SECONDS` before the answer without them begins, and that answer may take as long as today's (`HF_TIMEOUT_SECONDS`, 30). A single
provider that hangs costs about 5 seconds: the next one is asked, and the hanging one is asked last.

## In the chat log

Each lookup is a retrieval event of the type `tool`: its name, the arguments that passed the checks, `status`, how many items it found and the time. **Never what was found**, and
nothing the model wrote that didn't pass the checks. Experiments, which keep the record of each question, also keep what was looked up.

## Turning it on

It's off unless `ENABLE_CHAT_TOOLS=true`. While off, its library isn't installed in the image or loaded, and prompts are the same.

1. `pip install -r service_chat/requirements-mcp.txt`
2. Start the app with `ENABLE_CHAT_TOOLS=true`.

In a container, build with `--build-arg MCP_TOOLS=true`. A deployment would need that build argument and the setting in `deploy/targets.json`; neither is set up.

## Measured

On 2026-12-24, with `python evals/chat_tools.py` ([numbers](../evals/results/chat-tools-2026-12-24.json)). No language model was asked. The costs are estimates at about list price.

| | |
|---|---|
| Added to a child's question, tools offered | 1,923 characters (about 640 tokens), from about 8,800 |
| Added to the adult demo patient's | Nothing |
| A lookup's result | 459 characters (median), 3,476 at most |
| Making the server and listing its tools | 1.5 ms (median), 3.6 at most |
| A lookup, reading the record included | 38 ms (median), 235 at most, in memory on a laptop |
| Estimated cost of a child's question | $0.00038 without tools, $0.00044 offered and unused, $0.00083 with one lookup |

A lookup adds one model call, which is where the time goes: an answer takes one to two seconds, so expect about that much more. Not measured.

**The switch off changes nothing.** The 243 questions of `chat-scope` and three of one conversation were asked through the app with a fake model, on `main` and on this
change: the 449 requests to the model and the answers were identical, and `mcp` wasn't imported. Built as containers, on a laptop:

| Container | Image | Ready after | Memory |
|---|---|---|---|
| `main` | 66,872,660 bytes | 0.85 s | 67.8 MiB |
| This change, switch off | 9 KB more, the same packages | 0.84 s | 67.8 MiB |
| Built with `MCP_TOOLS=true`, switch on | 2.9 MB more, 12 more packages | 1.21 s | 89.3 MiB |

The live container has 512 MiB.

**Which questions could need a tool?** Labelled by hand, which is a judgment:

| Questions | Number | Tools offered | Could need one |
|---|---|---|---|
| `chat-facts` | 25 | 25 | 0 |
| `chat-scope` part `improve`, fair ones | 30 | 22 | 0 |
| `chat-scope` part `measure`, fair ones | 30 | 19 | 3 (a trend over all results, corrections of older ones, a table of all) |

In [`evals/chat_answers.py --past`](../evals/chat_answers.py), which asks about what is long ago, 3 of its 10 kinds of question need one.

### An experiment the owner could approve

On a local copy with the live model, once with the switch off and once on:

1. `chat-facts` and `chat-scope` part `measure`: does anything get worse, and do models look things up when they needn't? By
   [what a round costs](design-experiments.md#the-experiments), about $0.02 a time, **about $0.05 in all**.
2. `evals/chat_answers.py --past CHECK` with `ENABLE_CHAT_TOOLS=true` and without: does anything get better? About 30 answers each time, **under $0.04 in all**. Its judge expects
   "I can only see the newest" for the older results and visit, so read those answers by hand.

**Together under $0.10.** Nothing has been asked of a real model yet, so whether it calls these tools well is unknown.

## Left out

| | |
|---|---|
| MongoDB and Pinecone MCP servers, which the issue first named | Pinecone is gone and MongoDB is [set aside](databases.md). A general database server would also let the model write queries, over any patient |
| An MCP endpoint that other programs can connect to | Not needed, and it would be one more way to patient data. The [guideline search](design-guidelines.md) has one, over public documents only |
| The clinic agent's tools over MCP | The agent has its own loop and limits ([design](design-agents.md)) |
| Tools that write, such as booking | The chat only reads |
| Tools for the local models | No room for them |
| Looking up and search by meaning in one | [Search](design-search.md) has its own switch. Both can be on |

## Tasks

- [x] MCP server with read-only tools for one patient
- [x] MCP client and tool-call loop, with limits, behind a switch
- [x] Record tool calls in the chat log
- [x] Measure without a paid model
- [ ] Try it with the live model (needs the owner's yes)
