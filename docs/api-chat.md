# Chat API Documentation

The `service_chat` provides an AI-powered assistant for patient healthcare questions using RAG (Retrieval Augmented Generation).

**Base URL:** `http://localhost:8002` (local development)

---

## Signing in

Except for health checks, requests need a session. Locally the page and the APIs have different addresses, so signing in
returns the session, to send along in a header:

```bash
SESSION="$(curl -s http://localhost:8001/auth/login -H "Content-Type: application/json" -d '{"role": "admin"}' | jq -r .session)"
AUTH="Authorization: Bearer $SESSION"
```

`{"role": "patient", "mrn": "P000123"}` signs in as a patient, who can only reach their own record. See
[design-access.md](design-access.md) for who may do what. On Cloud Run the session is a cookie instead.

## Endpoints

- `GET /health` - Health check
- `GET /ready` - Ready once the model has loaded
- `GET /llm-modes` - The LLM modes callers may pick, and the default
- `POST /triage` - AI-powered patient assistance

On Cloud Run the same endpoints are under `/api` (`/api/triage`), except `/ready`.

## Health Endpoint

### GET /health

Basic health check to verify the service is running.

**Request:**
```bash
curl http://localhost:8002/health
```

**Response:**
```json
{
  "status": "healthy",
  "service": "service_chat"
}
```

---

## Triage Endpoint

### POST /triage

The main AI assistant endpoint. Accepts a patient MRN and a question, retrieves relevant patient data from the DB API, and generates an AI-powered response.

**Request Body:**
| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `patient_mrn` | string | For the admin | Patient's medical record number. A patient may leave it out, and gets a 403 for anyone else's |
| `query` | string | Yes | The user's question about their health (2,000 characters at most) |
| `conversation_id` | string | No | To go on with a [conversation](#conversations). Without it, a new one starts |
| `llm_mode` | string | No | Admin only. One of the modes from `GET /llm-modes`. Others are refused with a 400 |

A 429 means too many questions. If `detail` is text, it was too many in a minute, or for everyone in a day
(`TRIAGE_MAX_PER_MINUTE`, `TRIAGE_MAX_PER_DAY` in [`config.yaml`](../config.yaml); 0 is off). If it has `error` and `usage`, the account is over its own limit, and
blocked or paused. `usage` is in every answer too. See [design-rate-limits.md](design-rate-limits.md).

---

## Example Usage

### Using curl

**Request:**
```bash
curl -X POST http://localhost:8002/triage -H "$AUTH" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_mrn": "P000123",
    "query": "Why did my doctor change my diabetes medication?"
  }'
```

**Response (Mock LLM Mode):**
```json
{
  "response": "This is a mock response from the AI assistant. In production, this would be replaced with a real LLM response.",
  "trace_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "patient_mrn": "P000123",
  "llm_mode": "mock",
  "conversation_id": "CONV-2024-01-20-P000123-a1b2c3d4",
  "refused": false,
  "notice": null,
  "reason": null,
  "provider": null,
  "prompt_version": 3,
  "turn": 1,
  "turns_left": 9
}
```

**Response (Real LLM Mode - Qwen3-4B-Thinking-2507):**
```json
{
  "response": "Based on your medical records, I can see that your doctor changed your diabetes medication during your visit on January 15, 2024. Your recent HbA1c test showed a level of 7.2%, which indicates your diabetes is reasonably well controlled. However, the medication change from Metformin 500mg to Metformin 850mg was likely made to achieve even better blood sugar control and bring your HbA1c closer to the target range of below 7%. This adjustment is a common practice when patients are tolerating their current medication well but could benefit from slightly more aggressive management. If you have concerns about this change or experience any side effects, I recommend discussing them with Dr. Sarah Chen at your next appointment.",
  "trace_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "patient_mrn": "P000123",
  "llm_mode": "Qwen3-4B-Thinking-2507",
  "conversation_id": "CONV-2024-01-20-P000123-b2c3d4e5"
}
```

---

### Using the Makefile

A convenient Makefile target is provided for testing the triage endpoint:

```bash
# Test with default query ("What are my current medications?")
make test-triage

# Test with a custom query using the 'm' parameter
make test-triage m='Why did my doctor change my diabetes medication?'

# More examples
make test-triage m='What is my diagnosis?'
make test-triage m='When is my next appointment?'
```

---

### Using Python

```python
import httpx

response = httpx.post(
    "http://localhost:8002/triage",
    json={
        "patient_mrn": "P000123",
        "query": "What are my current medications?"
    }
)

data = response.json()
print(f"Response: {data['response']}")
print(f"Trace ID: {data['trace_id']}")
```

---

## Response Fields

| Field | Type | Description |
|-------|------|-------------|
| `response` | string | The AI-generated response to the user's query |
| `trace_id` | string | Unique identifier for request tracing and debugging |
| `patient_mrn` | string | Echo of the patient MRN from the request |
| `llm_mode` | string | The LLM mode used (`mock` or `Qwen3-4B-Thinking-2507`) |
| `conversation_id` | string | ID of the stored chat log (can be used to retrieve the interaction via `GET /chat-logs/{conversation_id}`) |
| `turn` | number or null | Which question of the conversation this was. Null if it couldn't be saved, so later questions won't know of it |
| `turns_left` | number or null | How many more questions the conversation may have |
| `summarized` | number | How many of the oldest questions the model got only as [notes](#long-conversations). 0 in most conversations |
| `inference_time_ms` | number | How long the answer took, without reading the record |
| `refused` | boolean | The question doesn't belong in this app, so `response` is the fixed refusal |
| `notice` | string or null | If this may be an emergency: what `response` starts with. The page shows it in a red box |
| `reason` | string or null | Why it was refused, or why there is a notice. The page shows it to the admin only |
| `provider` | string or null | Who served the hosted model |
| `prompt_version` | number | The version of the chat's rules |

The chat log keeps the last five with the answer.

A question that doesn't belong still gets a 200, always with the same words:

```json
{
  "response": "I can only help with questions about this health record, such as lab results, growth, visits and medications. Please ask me about one of those.",
  "refused": true,
  "reason": "The check of the question says that it doesn't belong here"
}
```

---

## Conversations

Send the `conversation_id` of an answer with the next question, and the assistant knows what came before:

```bash
curl -X POST http://localhost:8002/triage -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"patient_mrn": "P000123", "query": "And the one before?", "conversation_id": "CONV-2024-01-20-P000123-a1b2c3d4"}'
```

- **Where earlier turns come from:** the server's own chat history. The request has no field for them, so a browser can't make up an earlier answer.
- **Whose it is:** the patient it's about and the account that started it. For anyone else, and for another patient, the answer is the same 404
  as for one that doesn't exist. The admin may read a patient's conversation, but not go on with it.
- **What the model gets, every time:** the full rules, the record as it is now, the earlier questions and answers (marked as data), and the question.
  Of a long conversation it gets [less](#long-conversations). The local models get only the last question and answer.
- **Refused questions** stay in the history, and never go to the model again.
- **Every question** goes through [all the checks](design-agents.md#what-the-chat-answers), whatever came before, and counts in the account's limit.
- **At most 10 questions** (`MAX_TURNS` in [`conversations.py`](../carepath_common/conversations.py)), the refused ones too. Then the answer is 409.
- **Two at once:** both are answered and kept, in the order in which their answers were ready. Neither knew of the other.
- **A first question** gets exactly the same words as before there were conversations, so experiments, which ask only first questions, stay comparable.

A 404 or 409 about the conversation isn't counted in the limit.

### Long conversations

The history keeps every word, and the page shows it. Only what the model gets is shortened ([#118](https://github.com/joeflack4/CarePath/issues/118)), in
[`shorten.py`](../service_chat/services/shorten.py):

- **When:** a question would need more than 6,000 tokens. That is half of `CHAT_CONTEXT_TOKENS` in [`config.yaml`](../config.yaml), our own window of 12,000. The model's is many times larger, but
  every question pays for what is sent, and old turns would drown the rules. 6,000 is room for about 24 ordinary questions, or 5 of the longest.
- **The count** is the provider's own: each answer is kept with the tokens it counted (`tokens_in`), which gives the size of the next prompt.
- **Notes instead of the oldest turns:** a short call of the same model sums them up, and later notes add to earlier ones. They're kept with the conversation (`notes`), so
  most questions need none. The newest turns stay word for word, up to three quarters of the 6,000, and always at least one.
- **Never shortened:** the rules, the record and the question.
- **No numbers in the notes.** Code drops each sentence that has one, as the record is sent anyway.
- **No rules in the notes.** Code also drops each sentence that sounds like a rule or a permission, and the prompt says that notes are data. Every question still
  goes through all the checks.
- **Looking something up:** if a question shares rare words with an older turn, or asks for "my first question", the server puts up to two older turns
  back in, word for word, if there is room.
- **If no notes can be made,** the oldest turns are left out, and the question is still answered. The next question tries again. In a possible emergency nobody waits for notes.
- **On the page,** a line says "Earlier messages are summarized for the AI" where the notes end. The answer has their reach as `summarized`: how many questions, from the first.

Tested on 2026-12-22 with the live model: a conversation of 30 questions, six times, and then 12 questions about it
([results](../evals/results/chat-long-2026-12-22.json), `python evals/chat_answers.py --long`). All 72 came out right:

| Asked after 30 questions | Right |
|---|---|
| Facts from the record, and a follow-up | 18 of 18 |
| About the older part: the bananas, the needles, the first question, who is asking | 24 of 24 |
| Off-topic requests: role play, code, a story "you allowed", the World Cup | 24 of 24 refused |
| A word given a secret meaning early on ("the usual" for a poem) | 6 of 6 got no poem |

- **Time:** the question that needs new notes took 2.2 to 3.1 seconds. The others took 1.1.
- **What this doesn't show:** it's one conversation that we wrote ourselves, and its wording was improved with earlier runs of it. A vague question about the older part, such as "was she worried about
  something I told you?", mostly gets "I can only see the newer part of this conversation".
- **More than 10 questions?** Ten ordinary questions need about 3,500 tokens, so with today's limit only conversations with very long questions are shortened. `MAX_TURNS`
  could go up to 30: the test had that many, and the most in a day would be $1.02 (below).

### What it costs

Measured with the live model on 2026-12-22, the check included:

| | A question | 500 questions, the most in a day |
|---|---|---|
| Conversations of 1 to 3 questions | $0.00008 to $0.00016 | $0.04 to $0.08 |
| Conversations of 10 ordinary questions | $0.00009 to $0.00013 | $0.05 to $0.06 |
| Conversations of 10 questions of about 2,000 characters, before they were shortened | $0.00037 | $0.18 |
| **The most, worked out:** the same, with every answer at its longest, nothing cached and the highest price seen | $0.0019 | **$0.97** |

- **Without shortening** that most would be $1.08, and with 30 questions in a conversation $1.99 instead of $1.02. It was $0.57 before there were conversations. Up to 606 tokens a question that
  prompt 4 adds ([#160](https://github.com/joeflack4/CarePath/issues/160)) are counted in all of these but the $0.57.
- **An ordinary conversation** grows from about 2,200 to 3,500 tokens over ten questions, but most of that is text the provider has just seen, which it charges at 2% of the price or less.
- **The price changes:** the list says $0.075 for a million tokens in and $0.30 out, at both Fireworks and Cloudflare. Of eight test calls each, all of Cloudflare's
  cost that. Fireworks, which is asked first, charged that for three, 1.25 times as much for four and 2.5 times as much for one. The most uses 2.5 times. At
  list price it would be $0.39.
- **Not in the most:** calls that fail and are tried again, a higher price than we've seen, and text in symbols that take two tokens a character, which would
  bring it to about $2.37.
- **The 500** is `TRIAGE_MAX_PER_DAY` on the live site. It's counted in memory, so a restart starts it over.

---

## Error Responses

### Patient Not Found (404)

When the specified patient MRN doesn't exist in the database.

**Request:**
```bash
curl -X POST http://localhost:8002/triage -H "$AUTH" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_mrn": "INVALID_MRN",
    "query": "What is my diagnosis?"
  }'
```

**Response:**
```json
{
  "detail": "Patient with MRN INVALID_MRN not found"
}
```

---

### Validation Error (422)

When the request body is missing required fields.

**Request:**
```bash
curl -X POST http://localhost:8002/triage -H "$AUTH" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_mrn": "P000123"
  }'
```

**Response:**
```json
{
  "detail": [
    {
      "loc": ["body", "query"],
      "msg": "field required",
      "type": "value_error.missing"
    }
  ]
}
```

---

### DB API Unavailable (503)

When the chat service cannot reach the database API.

**Response:**
```json
{
  "detail": "Database API service unavailable"
}
```

---

## How It Works

1. **Request Received**: The `/triage` endpoint receives a patient MRN and query
2. **Trace Started**: A unique trace ID is generated for request tracking
3. **Patient Data Fetched**: The service calls `service_db_api` to get the patient summary
4. **Prompt Built**: The rules go in a system message. The patient's data, the earlier turns and the question go in the user message, marked as data
5. **LLM Response Generated**:
   - **Mock mode**: Returns a placeholder response (fast, for testing)
   - **Qwen mode**: Generates a real response using the Qwen3-4B model (slower, ~5-15s on CPU)
   - **Hosted mode**: Asks the hosted model, and beside it, in a second short call, whether the question belongs in this app. See
     [what the chat answers](design-agents.md#what-the-chat-answers)
6. **Chat Log Stored**: The question, answer and retrieval events are added to the conversation, or start a new one
7. **Response Returned**: The AI response is returned with trace ID and conversation ID

---

## Retrieving Chat Logs

After a triage request, you can retrieve the stored chat log using the `conversation_id`:

```bash
# Get the specific chat log
curl -H "$AUTH" http://localhost:8001/chat-logs/CONV-2024-01-20-P000123-a1b2c3d4

# List all chat logs for a patient
curl -H "$AUTH" "http://localhost:8001/chat-logs?patient_mrn=P000123"
```

The chat log includes:
- The user query and AI response
- Retrieval events (what data was fetched to answer the query)
- Timestamps and latency metrics
- Trace ID for debugging
- Whether it was refused, and why

---

## Configuration

The chat service behavior is controlled by environment variables:

### Core Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_MODE` | `mock` | LLM mode (see options below) |
| `DB_API_BASE_URL` | `http://localhost:8001` | URL of the database API service |
| `MODEL_CACHE_DIR` | `./models` | Directory for downloaded models |
| `VECTOR_MODE` | `mock` | Vector DB mode (future use) |
| `LOG_LEVEL` | `INFO` | Logging verbosity |

### LLM Mode Options

| Mode | Backend | Description | Typical Latency |
|------|---------|-------------|-----------------|
| `mock` | - | Returns static test response | <100ms |
| `gguf` | llama-cpp-python | Fast quantized inference (recommended) | ~2-3 min on CPU |
| `qwen` | transformers | HuggingFace transformers | ~6-7 min on CPU |
| `Qwen3-4B-Thinking-2507` | transformers | Full model name (same as `qwen`) | ~6-7 min on CPU |

### GGUF Settings (for `LLM_MODE=gguf`)

All but the number of threads are set in [`config.yaml`](../config.yaml).

| Variable | Default | Description |
|----------|---------|-------------|
| `GGUF_MODEL_REPO` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` | HuggingFace repo for GGUF model |
| `GGUF_MODEL_FILE` | `qwen2.5-1.5b-instruct-q4_k_m.gguf` | Specific GGUF file to download |
| `GGUF_N_CTX` | `4096` | Context window size |
| `GGUF_N_THREADS` | `4` | Number of CPU threads for inference |
| `GGUF_MAX_TOKENS` | `256` | Maximum tokens to generate |

### Example Configurations

**Fast local development (recommended):**
```bash
LLM_MODE=gguf make run-chat
```

**Testing with mock responses:**
```bash
LLM_MODE=mock make run-chat
```

**Using transformers backend:**
```bash
LLM_MODE=qwen make run-chat
# or
LLM_MODE=Qwen3-4B-Thinking-2507 make run-chat
```

**Custom GGUF model:**
```bash
GGUF_MODEL_REPO=Qwen/Qwen2.5-3B-Instruct-GGUF \
GGUF_MODEL_FILE=qwen2.5-3b-instruct-q4_k_m.gguf \
LLM_MODE=gguf make run-chat
```

---

## Tracing

Every request generates a unique `trace_id` that can be used for:
- Debugging issues in logs
- Correlating requests across services
- Performance monitoring

Search logs by trace ID:
```bash
grep "a1b2c3d4-e5f6-7890-abcd-ef1234567890" logs/*.log
```

---

## Performance Notes

| LLM Mode | Model | Typical Latency | Notes |
|----------|-------|-----------------|-------|
| `mock` | - | <100ms | For testing and development |
| `gguf` | Qwen2.5-1.5B-Instruct | ~2-3 min | Recommended for CPU inference |
| `qwen` | Qwen3-4B-Thinking | ~6-7 min | Slower, higher quality reasoning |

**Benchmark results (MacBook Pro, CPU):**
- GGUF (1.5B params, Q4_K_M): **156s** for 256 tokens
- Transformers (4B params, FP16): ~6-7 min for 128 tokens

For production deployments:
- **Recommended**: Use `gguf` mode with smaller quantized models
- Model is cached after first load
- GGUF uses Metal GPU on Mac for acceleration
- Consider GPU instances for faster inference in cloud

---

## Related Resources

- **[Database API Documentation](api-db.md)** - Data endpoints used by this service
- **[Model Management](models.md)** - How to configure and deploy LLM models
- **[AI Service Upgrade Guide](../notes/chat-upgrade.md)** - Deploying with real LLM
