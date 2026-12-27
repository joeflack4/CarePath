# Design: guideline and policy search

**Status:** being built. **Switch:** `guidelines.enabled` of a target in [`deploy/targets.json`](../deploy/targets.json).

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
