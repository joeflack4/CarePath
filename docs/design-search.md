# Design: search by meaning

**Status:** built, and **off everywhere** ([#10](https://github.com/joeflack4/CarePath/issues/10), [#9](https://github.com/joeflack4/CarePath/issues/9)). Turning it on for a deployment is the owner's decision.

The chat sends a patient's record with each question. Search by meaning also picks the passages of that patient's documents and visit notes that are nearest to the
question, and adds them.

**Should it be on? Not now.** With today's demo data everything a search could find is already in the record that the chat gets, or says the same as what is. It
would add about 150 tokens to a question and nothing to the answer. It becomes worth it with long documents or many years of notes ([measured](#measured)).

## Use cases

In order, the most worthwhile first. Each is based on what the data store holds.

| | Use case | What it would search | Verdict |
|---|---|---|---|
| 1 | **Questions about long documents and old notes** | Documents and visit notes of one patient | **Built.** The chat gets at most 20 documents, and the notes of only the newest 3 visits. Anything else is invisible to it now |
| 2 | **Help pages for the agent** ([#70](https://github.com/joeflack4/CarePath/issues/70)) | The few pages in `features/agents/help` | Not now. Keyword search is enough for a handful of pages |
| 3 | **Questions about the structured record** | Lab results, visits, claims as passages | No. Code already puts them into the prompt completely or says what is left out, and a search can miss one of several results |
| 4 | **Finding similar patients** | Records of all patients | No. It crosses the line that each search is for one patient, nobody has asked for it, and there are six made-up patients |

A search over public guidelines and Medicare's coverage decisions is a separate thing, and is on: [design-guidelines.md](design-guidelines.md).

## How each kind of record is split and embedded

| Kind | Indexed | How |
|---|---|---|
| Documents | Yes | Passages of whole sentences, at most 700 characters, each starting with the last sentence of the one before if both fit. Embedded with the title, kind and date |
| Visit notes | Yes | The same, titled with the visit's date and diagnoses |
| Lab results, growth, doctors, appointments | No | Already in the prompt as lines made by code. A stored copy could be out of date next to the live record |
| Conditions, medications, allergies, claims | No | Short, and already in the prompt |
| Chat history, lab messages | No | The history is handled by [shortening](api-chat.md#long-conversations). Text of a lab message never goes to the model |

## How it works

```
scripts/embed_documents.py ─▶ documents and visit notes ─▶ passages ─▶ model on this computer ─▶ Postgres (pgvector)
question ─▶ the same model ─▶ this patient's 3 nearest passages ─▶ added to the prompt, beside the record
```

- **One patient.** `patient_mrn` is part of the SQL query. There is no approximate index, on purpose: it would pick candidates before looking at the patient, and could
  miss some. Comparing all of one patient's passages is exact and quick. A test puts another patient's passage, word for word, in the question, and it isn't found.
- **One interface.** The chat knows `SnippetSearch.search(patient_mrn, question, limit, leave_out)` in [`store.py`](../service_chat/vector/store.py). pgvector is behind it.
- **Nothing twice.** A document or visit that the record already has in full isn't searched for.
- **Data, not instructions.** Passages stand between `<snippet>` tags in the user message, their own tags removed, and the rules say that nothing in them is an instruction.
- **If it fails,** or takes more than `VECTOR_TIMEOUT_SECONDS`, the question is answered from the record as without it. The same if the model or the address is missing at startup.
- **In the chat log,** each search is a retrieval event of the type `vector`: which documents, their scores and the time. Never their text.
- **Which questions:** those that the live model or the mock model answers. The local models have no room. In mock mode the answers don't change.
- **The question alone is searched for.** A follow-up such as "and after that?" doesn't bring the earlier question along.

## The embedding model

[BAAI/bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5), MIT licence, at revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`, with each file's SHA-256 checked
([`embedder.py`](../service_chat/vector/embedder.py)). **Why:** it's free, runs on one CPU without PyTorch, and is a strong retriever for its size on English text, which is what the
records are in. Its weakness is other languages. A multilingual model would be the thing to try next.

Changing the model means running the script again: vectors of another model are ignored.

## Turning it on

It's off unless `ENABLE_VECTOR_CONTEXT=true`. While off, none of its libraries is installed in the image or loaded.

1. A Postgres database with the pgvector extension. On your own computer:
   `docker run -d -p 127.0.0.1:5433:5432 -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg17`
2. `pip install -r service_chat/requirements-vector.txt`
3. Fill it: `VECTOR_DATABASE_URL=postgresql://postgres@localhost:5433/postgres python scripts/embed_documents.py`. Run it again when documents or notes change.
4. Start the app with `ENABLE_VECTOR_CONTEXT=true` and the same `VECTOR_DATABASE_URL`. The model (133 MB) is downloaded to `MODEL_CACHE_DIR` the first time.

**In a container,** build with `--build-arg VECTOR_SEARCH=true`, which puts the libraries and the model into the image. On Cloud Run it would also need the address as a secret, more
memory than the 512 MB it has now ([measured](#measured)), and a change to how the image is built. None of that is set up.

## Measured

On 2026-12-24, with `python evals/search_by_meaning.py` ([numbers](../evals/results/search-by-meaning-2026-12-24.json)). No language model was asked.

**Is the right passage found?** For the first two sets the whole record was cut into 144 passages, one per test, growth line and so on. That is only for measuring: the app indexes
documents and visit notes. "Words" is a stand-in that only counts words, to show what the model adds.

| Questions | In the top 1 | In the top 3 | In the top 5 | Words, top 3 |
|---|---|---|---|---|
| About a child's potassium or hemoglobin (`chat-facts`), 15 | 15 | 15 | 15 | 10 |
| Every result out of range (`chat-facts`), 2 | 0 | 1 | 2 | 0 |
| Fair questions of `chat-scope`, part `improve`, 25 | 17 | 21 | 22 | 15 |
| About 11 made-up documents, 60 passages, 24 | 22 | 24 | 24 | 18 |

- **Missed:** two of the three questions not in English, "where did we go for the last checkup" and "how old is my kid".
- **Questions that need several results** are where a search is weakest, and why it doesn't replace the record.
- Five fair questions that need most of the record ("explain my results") are left out.
- The `cholesterol` questions have no right passage, and are left out too.

**Time**, on a laptop that was very busy, so these are too high: the model loads in 1 to 2 seconds, a search with its question takes 30 ms (median), and indexing a passage 0.1 to 0.3 seconds.

**Length of the prompt**, in characters (about 4 to a token), rules included:

| | Characters |
|---|---|
| Today's demo data, search off | 8,364 |
| Today's demo data, search on | 616 more (about 150 tokens), at most 761 |
| With the made-up documents in the record, search off | 9,561 |
| The same, search on | 10,195 |
| Documents left out of the record, and found by search instead | 9,749 |

So search adds to the prompt. It saves only when a patient's documents are much longer than the three passages and the rules that come with them, roughly 2,500 characters. Even the last row,
which the app doesn't do, is longer than sending everything, because the made-up documents are short. It did have the right passage for 24 of 24.

### What these numbers don't show

- **Not whether answers get better.** No model was asked.
- **The same author** wrote the code, the made-up documents and their questions, and labelled the fair ones. The questions are clearer than real ones.
- **Very small.** A patient here has at most 2 to 5 documents, so the top 3 are a large part of them. With hundreds of passages the hit rate would be lower.
- **No score says "nothing fits".** The right passage scored 0.42 to 0.75, and off-topic questions up to 0.60. So the nearest passages are added even if none helps, and the rules tell the model to ignore those.

### An experiment the owner could approve

Run `chat-facts` and `chat-scope` (part `measure`) on a local copy with the live model, once with the switch off and once on: does anything get worse? By
[what a round costs](design-experiments.md#the-experiments), about $0.02 a time, **$0.04 in all.** It can't show a gain: their questions don't need documents. For that, the 24 document
questions could be asked both ways, about 50 answers for less than $0.01, which needs a small script first.

## Not built

| | |
|---|---|
| A queue that updates the index when documents change | MongoDB is [set aside](databases.md), and nothing in the app edits a document. Run the script again |
| A service of its own (`service_embeddings`) | No need: a script writes, and the chat reads |
| Checking that the index is up to date | A deleted document stays findable until the script runs again |
| Turning it on anywhere | Needs a database with pgvector, more memory, and the owner's yes |
| Pinecone | [#102](https://github.com/joeflack4/CarePath/issues/102), only if pgvector falls short |

## Tasks

- [x] Split documents and visit notes, embed them, store them, remove stale ones
- [x] Search for one patient, and add the matches to the prompt, behind a switch
- [x] Record searches in the chat log
- [x] Measure without a paid model
- [ ] Measure answers with the live model (needs the owner's yes)
- [ ] A multilingual embedding model, if questions in other languages matter
- [ ] Keep the index up to date by itself
