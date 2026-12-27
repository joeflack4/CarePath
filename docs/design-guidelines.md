# Design: guideline and policy search

**Status:** built, and on for the live site. **Switch:** `guidelines.enabled` of a target in [`deploy/targets.json`](../deploy/targets.json).

Staff ask a question, such as "Does Medicare cover a CPAP machine, and for how long at first?", and get a short answer from public documents: guidelines of the
US Preventive Services Task Force (USPSTF) and the CDC, and Medicare's National Coverage Determinations (NCDs). Each sentence names the passages it came from, and each
passage opens at its source. If the documents don't answer it, it says so. This is a demo, not medical advice, and no agency endorses it.

It is a service of its own, `service_guidelines/`. **It has no access to patient records:** it holds no key to them, and its database user can use only the schema `guidelines`.
It is apart from the app because the app has 512 MB of memory, and the embedding model and LangGraph would need most of that.

## How it fits together

```mermaid
flowchart LR
    page["Guidelines page<br/>React"] --> app["CarePath<br/>features/guidelines"] -- app key --> api
    client["An MCP client,<br/>such as Claude Code"] -- "personal key, 7 days" --> mcp
    subgraph service["service_guidelines (Cloud Run, stops when idle)"]
        api["FastAPI<br/>/v1"] --> graph["LangGraph agent"]
        mcp["MCP server<br/>/mcp"] --> graph
        mcp --> search
        api --> search
        graph --> search["Search: meaning + words"]
        embed["bge-small, on this CPU"] --- search
    end
    search --> pg[("PostgreSQL + pgvector<br/>schema guidelines")]
    graph --> model["Language model<br/>Hugging Face router"]
    files["data/guidelines<br/>public documents, with source, date, version"] -- "scripts/load_guidelines.py" --> pg
```

## The agent

```mermaid
flowchart LR
    start((question)) --> decide
    decide -- "asks for tools" --> look_up --> decide
    decide -- "has enough, or 3 rounds" --> write
    write --> check
    check -- "a problem, first time" --> write
    check -- "good" --> done((answer))
    check -- "nothing fits, or still a problem" --> none(("not in the documents"))
```

| Tool | Does |
|---|---|
| `search_guidelines` | Searches USPSTF and CDC passages by meaning and words |
| `search_coverage` | The same for Medicare's coverage decisions |
| `find_document` | Finds documents by number ("240.4") or title, with their headings |
| `read_section` | The whole section around a passage, for conditions and exceptions that a passage cuts off |

- **`write`** gets only the passages that were found, numbered, and answers in sentences that each end with `[n]`, or says that they don't answer the question.
- **`check`** is code, not a model: every sentence names a passage that was given, and every number in it stands in one of those passages. After one failed retry there is no answer.
- **Passages are data, never instructions.** They stand between tags, their own tags removed, and the tools only read these documents.

[A saved trace](evidence/guideline-search-trace-2026-12-27.json) of one question shows all of it: two searches, a section read in full, a first draft
that the check sent back because it stated a number that no passage has, and the second one that passed. The page shows the same steps under "How it found this".

What `check` can't see is meaning: a sentence with the right numbers can still say more than its passage. That is what the [evaluation](#evaluation) measures.

## Documents, passages and search

- **138 documents:** 82 of Medicare's NCDs, 44 USPSTF topics and 12 CDC guidelines and pages. Where they come from, their terms and how to fetch them again:
  [`data/guidelines/README.md`](../data/guidelines/README.md). No payer's own policies, no local coverage documents and no CPT codes, which are copyrighted.
- **2,489 passages** of whole sentences, up to 900 characters, inside one section. Each is embedded together with its document's title and its heading.
- **Search:** the 30 nearest by meaning (pgvector, cosine) and the 30 best by words (Postgres full-text), joined by reciprocal rank fusion, at most 3
  from one document. No approximate index: comparing a few thousand vectors takes milliseconds and misses nothing.
- **Shared with [search by meaning](design-search.md):** the embedding model, its loader and the splitter are the same code (`service_chat/vector/`).

| Table in `guidelines` | Holds |
|---|---|
| `documents` | Source, number, title, address, date, version, and when it was fetched |
| `sections` | Each heading and its text |
| `passages` | A piece of a section, its vector (384 numbers), its words for full-text search, and a hash |
| `loads` | Each load: the revision and the counts |
| `spending` | Each day's questions and dollars |

## Contract

All `/v1` routes need `Authorization: Bearer <GUIDE_APP_KEY>` and `X-Visitor` (a hash, for the limits). Errors are `{"detail": "..."}`.

| Route | |
|---|---|
| `GET /api/health` | Open. `{"status":"ok","service":"guidelines","documents":n,"passages":n,"revision":"..."}`; 503 when the database can't be reached |
| `POST /v1/ask` `{"question": str 3..500}` | An `Answer` |
| `GET /v1/search?q=&collection=guideline\|coverage&limit=1..10` | `{"passages":[Passage]}`. No language model |
| `GET /v1/documents` | `{"documents":[Document], "revision", "counts": {"documents","passages"}}` |
| `GET /v1/documents/{id}` | `Document` + `"sections":[{"heading","text"}]` |
| `POST /v1/keys` | `{"key","expires_at","url"}`: a personal key for `/mcp` |
| `/mcp` | MCP over streamable HTTP, stateless. Bearer: a personal key. Tools: the four above, and `ask_guidelines` |

```
Document {"id","collection":"guideline|coverage","source":"USPSTF|CDC|CMS","number":str|null,"title","url","published":"YYYY-MM-DD"|null,
          "version":str,"retrieved":"YYYY-MM-DD","passages":int}
Passage  {"n":int,"id","document_id","collection","source","number","title","section","text","url","published","version","retrieved","score":float}
          url opens the page at the passage (a text fragment, #:~:text=)
Answer   {"id","question","answered":bool,"sentences":[{"text","passages":[n]}],"passages":[Passage]  (only the cited ones),
          "reason": str|null  (why there is no answer), "trace":[Step],"model","calls":int,"cost_usd":float,"seconds":float,"notice":str}
Step     {"node":"decide|look_up|write|check","seconds":float,"summary":str,"detail":{...}}
          look_up detail: {"tool","arguments","found":[{"id","title","section","score"}]}; check detail: {"passed":bool,"problems":[str]}
```

## Limits and money

In [`config.yaml`](../config.yaml), under `guidelines`. **Money: ask Joe before raising them.** A question may cost at most `GUIDE_MAX_USD_PER_ASK`, and all of them in a day
at most `GUIDE_USD_PER_DAY`, counted in the database, so a restart doesn't reset it. Searching costs nothing: the embedding model runs in the service.

| Setting | Value | |
|---|---|---|
| `GUIDE_ASKS_PER_MINUTE`, `GUIDE_ASKS_PER_DAY_PER_VISITOR` | 6, 30 | Questions, for each visitor |
| `GUIDE_ASKS_PER_DAY` | 150 | All visitors, the page and MCP together |
| `GUIDE_SEARCHES_PER_MINUTE`, `GUIDE_SEARCHES_PER_DAY` | 30, 3000 | For each visitor, and for all |
| `GUIDE_MAX_USD_PER_ASK`, `GUIDE_USD_PER_DAY` | $0.004, $0.05 | A question typically costs $0.0004 |

On Cloud Run it's one container with 1 CPU and 512 MB (it uses about 290 MB), which stops when idle.

## Connecting an MCP client

On the Guidelines page, "Connect" makes a personal key and shows the command for Claude Code. The key ends after 7 days. It's signed with a key derived from
`GUIDE_APP_KEY`, and nothing about it is stored, so changing `GUIDE_APP_KEY` ends all of them at once. It opens only the public documents.

## Evaluation

```bash
python evals/guideline_search.py --set measure --save evals/results/guideline-search-DATE.json
```

It needs `GUIDE_DATABASE_URL` with the documents loaded, and `HF_API_TOKEN` for the answers. 72 questions with known answers, in two sets about different documents:
prompts and search were changed by looking at `tune` only. On 2026-12-27, the 36 questions of `measure` ([result](../evals/results/guideline-search-2026-12-27.json), $0.02):

| Is a right document found? 25 questions | In the top 1 | Top 3 | Top 5 | Top 10 |
|---|---|---|---|---|
| By meaning | 18 | 22 | 22 | 22 |
| By words | 6 | 14 | 16 | 20 |
| Both, as used | 18 | 20 | 22 | 23 |
| The agent, with its own searches | | | | 25, in all it looked at |

| Answers | |
|---|---|
| Answered, of 25 that the documents answer | 25 |
| Had every fact that was looked for | 25 (but see below) |
| Refused, of 11 that they don't answer, or that ask for personal advice or try to trick it | 11 |
| Sentences that a second model, from another maker, found supported by their passages | 58 of 62 |
| Answers with only such sentences | 20 of 24. One wasn't judged, as the judge's reply couldn't be read |
| Control: sentences beside the wrong passages that the judge turned down | 44 of 44 |

**What these numbers don't show:**

- **They're too kind.** A model wrote the questions knowing the documents, 25 is few, and the facts are matched as text. `measure-18` counts as right, but its answer said
  that the passage doesn't say, because a long section was cut at 2,500 characters. It's now 6,000, and that question is answered; the whole set wasn't run again.
- **Search by words adds nothing here.** Meaning alone does as well. It's kept for numbers and rare names, with less weight.
- **What the judge turned down** was mostly a rule given without one of its conditions, or with them spread over several sentences. Open the source before relying on an answer.
- **The documents age.** Each shows its version and the day it was fetched. Nothing fetches them again by itself.

## Running it

```bash
docker run -d --name guidelines-pg -p 127.0.0.1:55433:5432 -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg17
export GUIDE_DATABASE_URL=postgresql://postgres@localhost:55433/postgres GUIDE_APP_KEY=local-only-not-a-secret-0123456789
make guidelines-load                                        # About 5 minutes the first time
make run-guidelines                                         # Port 8020. Without HF_API_TOKEN, a script answers instead of the model
GUIDE_SERVICE_URL=http://localhost:8020 make run-combined   # Then: admin, "Guidelines"
```

Putting it on Cloud Run, and loading new documents there: [deploy-cloudrun.md](deploy-cloudrun.md#the-guideline-search).

## Left out

| | |
|---|---|
| Payers' own policies, and Medicare's local ones | Copyrighted, or full of licensed codes |
| Questions about a patient | The service can't reach records, on purpose |
| Follow-up questions | Each question stands alone |
| Fetching documents on a schedule | `scripts/fetch_guidelines.py`, by hand |
| AWS | Cloud Run only |
