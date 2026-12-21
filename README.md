# AI-Powered Customer Support Copilot

A FastAPI backend where support agents manage customer tickets. An AI provider (Gemini, OpenAI, Anthropic Claude, or a compatible service you add) analyzes each ticket and drafts a reply, grounded in company documents. Each draft comes with citations, a confidence check, and an escalation recommendation. **The AI never sends anything to a customer.** A support agent reviews and approves every reply.

This is Phase 2 of the project. The Phase 1 ticket APIs and business logic are unchanged. The AI layer now supports multiple providers, a knowledge base with hybrid search, grounded and checked answers, a repeatable evaluation, tracing, and reliability safeguards.

## Tech stack
- Python, FastAPI, Pydantic
- PostgreSQL with SQLAlchemy
- AI providers: Google Gemini (`google-genai`), OpenAI and Groq (REST via `httpx`), and Anthropic Claude (official `anthropic` SDK). Other OpenAI-compatible services, such as DeepSeek, Mistral, Together AI and OpenRouter, can be added through the API
- Hybrid retrieval: BM25 keyword search and vector search, fused and reranked (our own code, see below)
- `pypdf` for PDF text extraction
- Redis (optional) for a shared cache
- `cryptography` (Fernet) to encrypt saved API keys
- Pytest, with fake providers. The automated tests make no paid API calls.

## Project structure
```
app/
  main.py                 app entry point, routers, error handlers
  api/                    URL routes: tickets (incl. /assist), llm_config, knowledge (incl. /search),
                          evaluations, observability (/api/llm/metrics), dependencies (cache, rate limit)
  models/                 database tables: tickets, llm_config, knowledge (+ embeddings), trace (traces, evaluation runs)
  schemas/                request and response shapes (assist, search, ticket, knowledge, llm_config)
  repositories/          database reads and writes
  services/
    llm_service.py        ticket analysis prompt, tool-calling loop, structured-output checks
    grounded_assist_service.py   grounded drafts: retrieval -> prompt -> checks -> citations
    retrieval.py          query rewriting, BM25, vector ranking, fusion, reranking, caching
    embeddings.py         embedder interface, offline hashing embedder, batching
    knowledge_service.py  upload, extract, chunk, embed, index
    evaluation_service.py RAG evaluation metrics and reports
    prompts.py            versioned prompts
    tracing.py, metrics_service.py   per-request traces, token and cost tracking, metrics
    text_metrics.py       offline quality scores for replies
    cache.py, rate_limit.py          cache (memory or Redis), per-client rate limiting
  integrations/           AI providers (gemini_client, openai_client, anthropic_client), base interface, factory,
                          errors.py (clear error messages), resilience.py (retries and fallback)
  core/                   settings, database connection, migrations (upgrades older tables), encryption, exceptions
knowledge_base/           sample company documents (FAQ, policy, troubleshooting, product, resolved tickets)
evaluation/
  datasets/rag_eval.json  evaluation questions, expected sources, expected outcome, reference answers
  reports/                latest run (latest.md, latest.json)
  datasets/example_answers.json  hand-written replies of known quality
  run_evaluation.py       command that runs the evaluation
  examples.py             command that shows what each label means (free, no AI calls)
scripts/
  seed_knowledge.py       loads the sample documents into the database
frontend/                 the web pages, one per task (plain HTML, CSS and JavaScript, no build step)
  *.html                  one file per page
  css/app.css             styles shared by every page
  js/layout.js            the sidebar navigation
  js/common.js            shared helpers: API calls, safe HTML, messages, ticket picker
  js/pages/               one script per page
tests/                    automated tests (no live AI calls)
```

## Setup

1. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. Install the packages:
   ```powershell
   pip install -r requirements.txt
   ```
3. Create the database `ai_support` in PostgreSQL.
4. Copy `.env.example` to `.env` and fill in your values. Never commit `.env` (it is listed in `.gitignore`).
5. Generate an encryption key for saved API keys and put it in `.env` as `ENCRYPTION_KEY`:
   ```powershell
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
   Keep a backup of this key. If it is lost, saved API keys cannot be decrypted.
6. Start the server. Tables are created, and older ones upgraded, automatically on startup. Saved AI configurations are kept. The new Phase 2 tables are `knowledge_embeddings`, `llm_traces`, `evaluation_runs` and `reply_drafts`.
   ```powershell
   uvicorn app.main:app --reload
   ```
7. Load the sample knowledge base. This is safe to run more than once. It also fills in embeddings for any older chunks:
   ```powershell
   python scripts/seed_knowledge.py
   ```

## Configuration

| Setting | Purpose |
|---------|---------|
| `DATABASE_URL` | PostgreSQL connection |
| `LLM_PROVIDER` | `gemini`, `openai` or `anthropic`. Used when no saved configuration is active |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini settings |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | OpenAI settings |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Anthropic settings (default model `claude-opus-5-5`) |
| `ENCRYPTION_KEY` | Encrypts API keys saved through the `/api/llm` endpoints |
| `LLM_TIMEOUT_SECONDS` | Maximum wait for one provider call (default 30) |
| `LLM_MAX_RETRIES` | Retries after a failed provider call (default 2) |
| `LLM_RETRY_BACKOFF_SECONDS` | Base wait between retries; it doubles each time (default 0.5) |
| `LLM_RETRY_BUDGET_SECONDS` | No new retry starts after this long (default 45) |
| `FALLBACK_LLM_PROVIDER` | Provider to switch to when the main one keeps failing. Empty = none. A model chosen with **Use as backup** on the AI providers page is used first |
| `RATE_LIMIT_PER_MINUTE` | Requests per minute per client on AI endpoints (default 30) |
| `REDIS_URL` | If set (for example `redis://localhost:6379/0`), the cache and the rate limits are shared through Redis. If empty, each server process has its own |
| `CACHE_TTL_SECONDS` | How long cached search results are kept (default 300) |
| `RETRIEVAL_TOP_K` | Number of passages sent to the model per answer (default 4) |
| `EMBEDDING_BATCH_SIZE` | Chunks embedded per batch when documents are uploaded (default 64) |
| `LLM_PRICING_JSON` | Prices per million tokens, used for cost estimates. Empty = no cost estimates |

Model names change over time. Check the provider's documentation before you rely on a default.

## Run the tests
```powershell
pytest -v
```
The tests use an in-memory SQLite database and fake AI providers. They do not use your PostgreSQL database, and they make no paid API calls. There are 353 tests, covering every item in the Phase 2 testing requirements.

## Run the evaluation
```powershell
python -m evaluation.run_evaluation
```
This runs the 15 cases in `evaluation/datasets/rag_eval.json` against the knowledge base and the configured AI provider, then stores the run in the database and writes `evaluation/reports/latest.md` and `latest.json`. It makes one provider call per case. The same run can be started through the API with `POST /api/evaluations/run`, or from the Evaluation page.

To see an example of a good answer, weak retrieval and an unsupported answer, run:
```powershell
python -m evaluation.examples
```
This is free: it calls no AI provider and does not touch your database. It replays hand-written replies through the real search, checks and scoring, and writes `evaluation/reports/examples.md`.

## Web pages

Open http://127.0.0.1:8000 after starting the server. Every page has the same sidebar, which becomes a menu on small screens.

| Page | File | Task |
|------|------|------|
| All tickets | `index.html` | List tickets, see details, change status, delete |
| New ticket | `new-ticket.html` | Create a ticket |
| Ticket analysis | `analyze.html` | Classify a ticket with AI |
| Grounded replies | `assist.html` | Draft a reply with sources, then approve or reject it |
| Documents | `documents.html` | Upload, list and delete knowledge base documents |
| Search | `search.html` | Search the knowledge base with filters |
| Evaluation | `evaluation.html` | Run the evaluation, see the scores and browse past runs |
| Request traces | `traces.html` | Follow one AI request step by step: search, reranking, tools, AI answer, cost and errors |
| Usage metrics | `metrics.html` | Requests, speed, tokens and cost |
| AI providers | `settings.html` | Add providers and models, test the connection, switch, edit and delete |

To add a page, create the HTML file and its script in `js/pages/`, and add one line to `NAVIGATION` in `js/layout.js`. A test checks that every page is in the navigation.

## API endpoints

### Tickets
| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/tickets` | Create a ticket |
| GET | `/api/tickets` | Get all tickets |
| GET | `/api/tickets/{id}` | Get a ticket by ID |
| PATCH | `/api/tickets/{id}` | Update a ticket |
| DELETE | `/api/tickets/{id}` | Delete a ticket |
| POST | `/api/tickets/{id}/analyze` | Classify a ticket with the active AI provider. The AI can call `lookup_ticket` and `search_knowledge` while it works |
| POST | `/api/tickets/{id}/escalation` | Hand the ticket to a person, with a reason |
| DELETE | `/api/tickets/{id}/escalation` | Mark the escalation as handled |
| POST | `/api/tickets/{id}/assist` | **Draft a grounded reply with citations.** Does not change the ticket |
| POST | `/api/tickets/{id}/assist/stream` | The same, as server-sent events |
| GET | `/api/tickets/{id}/replies` | Every AI draft for the ticket and its review, newest first |
| POST | `/api/tickets/{id}/replies/{reply_id}/approve` | Approve a draft: send `agent_name` and the final (possibly edited) `final_response` |
| POST | `/api/tickets/{id}/replies/{reply_id}/reject` | Reject a draft: send `agent_name` and an optional `note` |

### Knowledge base
| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/knowledge/documents` | Upload a PDF, TXT or Markdown file. It is extracted, chunked and embedded |
| GET | `/api/knowledge/documents` | List documents |
| DELETE | `/api/knowledge/documents/{id}` | Remove a document and its chunks |
| POST | `/api/knowledge/search` | Hybrid search. Returns ranked passages with their source document |

### Evaluation and observability
| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/evaluations/run` | Run the evaluation dataset and store the result |
| GET | `/api/evaluations/runs` | Every stored run with its summary, newest first |
| GET | `/api/evaluations/runs/{id}` | One stored run with the result of every question |
| GET | `/api/llm/traces` | Recorded AI requests, newest first. Filters: `ticket_id`, `operation`, `status`, `prompt_version`; pages: `limit`, `offset` |
| GET | `/api/llm/traces/{id}` | One request step by step, with its quality scores |
| GET | `/api/llm/prompts` | Every prompt version with its exact wording |
| GET | `/api/llm/metrics` | Requests, AI calls (tool rounds, retries and fallback included), errors, latency (average, p95 and per model), tokens, estimated cost, cache hit rate, counts by status, model and prompt version |

### AI providers and models
| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/api/llm/providers` | List built-in and custom providers, each with its models (keys masked) |
| POST | `/api/llm/providers` | Add a provider, optionally with its first model |
| PUT | `/api/llm/providers/{id}` | Change a provider (only the shared API key of a built-in one) |
| DELETE | `/api/llm/providers/{id}` | Delete a custom provider that has no models left |
| POST | `/api/llm/providers/{id}/models` | List the chat models an API key can use. The key is not saved |
| POST | `/api/llm/configurations` | Save a model under a provider |
| POST | `/api/llm/configurations/test` | Test connection: sends one short message to a saved or unsaved model |
| GET | `/api/llm/configurations` | List saved configurations (keys masked) |
| GET | `/api/llm/configurations/{id}` | Show one configuration |
| PUT | `/api/llm/configurations/{id}` | Change a configuration (send `api_key` only to replace it) |
| DELETE | `/api/llm/configurations/{id}` | Delete a configuration (not allowed while it is active) |
| POST | `/api/llm/configurations/{id}/activate` | Make this configuration the active one |
| POST | `/api/llm/configurations/{id}/fallback` | Use this model when the active one keeps failing |
| DELETE | `/api/llm/fallback` | Stop using a saved fallback model |
| GET | `/api/llm/active` | Show the active configuration |

Only one configuration is active at a time. When none is active, the `.env` settings are used.

- **Adding a provider:** on the AI providers page, click **Add New AI Provider**, choose the provider type (OpenAI, Google Gemini, Groq or Anthropic Claude), enter the API key and choose a model. **Save** tests the connection first. If the test fails, you can cancel or save anyway. You can save as many models as you like and switch with **Use this**. Saving a model that is already in the list replaces its key.
- **The model list:** before a key is entered, the page offers a short list from `app/integrations/model_catalog.py`. With a key, it asks the provider which models that key can use, and leaves out models that cannot answer tickets, such as speech and image models.
- **Other services:** the page offers the four providers above. Any other OpenAI-compatible service can still be added with `POST /api/llm/providers` (name, `base_url`, `api_key`, `model`), without `/chat/completions` in the base URL. It then appears in the list on the page. A service with an API unlike OpenAI's, Anthropic's and Gemini's needs a new client class in `app/integrations/`.
- **Keys:** a provider can have one key shared by all its models, and a model can have its own. A saved key is only sent to the address it was saved for, so changing a base URL means entering the key again.
- **Models:** any model ID can be entered. The model must support tool calling, because ticket analysis uses it. Test connection checks this too.
- **Access:** the app has no login, so anyone who can open it can change these settings and make the server call an address they enter. Keep it on a trusted network.

### Example: draft a grounded reply
```powershell
curl -X POST http://127.0.0.1:8000/api/tickets/1/assist -H "Content-Type: application/json" -d "{\"category\": \"Billing\"}"
```
Example response (shortened; values are illustrative):
```json
{
  "ticket_id": 1,
  "status": "answered",
  "suggested_response": "Please check that your card number, expiry date and security code are correct [S1]. ...",
  "unverified_draft": null,
  "category": "Billing",
  "priority": "High",
  "sentiment": "Negative",
  "escalation_recommended": false,
  "review_reasons": [],
  "confidence": "high",
  "citations": [{"source_number": 1, "filename": "troubleshooting_payments.md", "title": "Payments and billing troubleshooting", "excerpt": "..."}],
  "retrieval": {"rewritten_query": "...", "cache_hit": false, "candidates": 4, "sources_shown_to_model": 2},
  "prompt_version": "grounded_support@v1",
  "provider": "gemini",
  "model": "gemini-3.5-flash-lite",
  "trace_id": 7,
  "requires_agent_approval": true,
  "reply_id": 3
}
```

### Error responses
- `404`: the ticket, document or configuration does not exist
- `409`: duplicate configuration name, trying to delete the active configuration, or reviewing a draft that was already reviewed or replaced
- `413` / `415` / `422`: file too large / unsupported type / missing or invalid input
- `429`: rate limit reached. The `Retry-After` header says how long to wait
- `502`: the AI provider failed, returned an invalid response, or is not configured (ticket analysis only)
- `500`: database or encryption-setup error (details are hidden from the client)

Assist failures return `200` with `status: "needs_review"` instead, so the agent can answer the ticket by hand.

## How a grounded reply is produced

1. **Query rewriting.** The ticket's subject and description are reduced to key words (stopwords removed, word forms matched), then expanded with related words. For example, "charged" also searches for "payment", "billing" and "duplicate". The expansion is rule-based. It does not call an AI model.
2. **Filters.** Optional `category` and `document_type` limit which documents are searched.
3. **Keyword ranking.** BM25 scores every chunk for the key words.
4. **Vector ranking.** The query and every chunk are embedded, and cosine similarity ranks the chunks.
5. **Fusion.** The two rankings are combined with reciprocal rank fusion, so a chunk that ranks well on either list rises.
6. **Reranking.** The best 20 candidates are rescored. The score favours chunks that contain more of the ticket's key words and two neighbouring key words in order.
7. **Evidence check.** A chunk counts as a source only if it contains at least 20% of the key words and at least two of them (or all of them, for a one-word question). If no chunk qualifies, the status is `insufficient_evidence` and no answer is offered.
8. **Generation.** The model receives the numbered sources (`[S1]`, `[S2]`, ...) and must answer with a JSON object. It also reports whether the sources answer the ticket, whether they conflict, and its confidence.
9. **Checks.** The reply is verified only if all of these pass:
   - the JSON matches the schema (one retry if it does not)
   - the model says the sources answer the ticket
   - it cites at least one source, and every cited number is a source it was given
   - the sources do not conflict
   - confidence is not `low`
   - every figure in the reply (amount, date, version) appears in a cited source or in the ticket
   - at least 40% of the reply's key words come from the cited sources

   Otherwise the status is `needs_review`, and the draft appears only in `unverified_draft`, clearly marked as unchecked.
10. **Trace.** Every step is recorded (see Observability).

### Status values
| Status | Meaning | `suggested_response` | `unverified_draft` |
|---|---|---|---|
| `answered` | Cited and passed every check | Yes | No |
| `needs_review` | A draft exists but a check failed (conflict, missing or invented citation, low confidence, invalid output, or the AI service is down) | No | Only if the model returned a draft |
| `insufficient_evidence` | The knowledge base does not answer the ticket | No (a fixed "please review manually" message) | No |

`escalation_recommended` is `true` for every status except `answered`, and also when the model says so or the priority is `Critical`.

### Human escalation
A ticket is escalated automatically when a reply is not verified (`needs_review` or `insufficient_evidence`), when the priority is `Critical`, or when the AI asks for a person. An agent can also escalate any ticket on the All tickets page. An escalated ticket shows why, and **Escalated only** (`GET /api/tickets?escalated=true`) lists the tickets that are waiting. It stays there until an agent marks it as handled. The app does not notify anyone.

The first draft from Ticket analysis is not checked against the knowledge base. The pages say so and point to Grounded replies.

### Agent review
Every draft is saved as `pending` in `reply_drafts`. A support agent then approves it (after editing it if needed) or rejects it. The original AI draft is kept next to the approved text.

- A draft can be reviewed once. Drafting again marks an older unreviewed draft `superseded`.
- For `insufficient_evidence`, the agent must write the reply. The "please review manually" message cannot be approved.
- Approval only records the decision. The app has no code that sends anything to a customer.
- The app has no login, so the agent's name is typed in and is not verified.

### Prompt versions
Prompts live in `app/services/prompts.py`, keyed by version: `ticket_analysis` for Ticket analysis and `grounded_support` for Grounded replies, both at `v1`. Each trace records the version used (for example `grounded_support@v1`), and so does each saved reply draft. To change the wording, add a `v2` and point `ACTIVE_VERSIONS` at it. The old version stays available to compare against. Never edit an existing version, because old answers would then point to wording that did not produce them. A test fails if one is edited.

## Knowledge base

- Upload PDF, TXT (UTF-8) or Markdown files. Files over 5 MB and password-protected PDFs are refused.
- Text is split into chunks of up to 800 characters, keeping paragraphs together where possible, with a 100-character overlap.
- Each chunk is embedded in batches (`EMBEDDING_BATCH_SIZE`).
- The sample knowledge base includes: an FAQ, a refund and cancellation policy, an older 2023 refund update that **deliberately disagrees** with it (used to test conflict handling), a product guide on payment methods, a payments troubleshooting guide, and resolved login and app tickets.

## Caching policy

| Data | Cached? | Why |
|---|---|---|
| Knowledge base search results | Yes, for `CACHE_TTL_SECONDS` | They hold only company documents and can be rebuilt at any time |
| AI replies and ticket analyses | No | They depend on one customer's ticket, and an agent should get a fresh answer |
| Ticket text, customer details, API keys | Never | Sensitive. The question itself is only part of a hashed key |

- **After a change:** the cache key includes a knowledge base version that is read from the database. Every upload, delete or new embedding changes it, so an older result is never used, even if the change came from the seed script or Redis was down at the time.
- **After a code change:** the key also includes the embedder and the stored fields, so results saved by a different version of the app do not match.
- **Storage:** with `REDIS_URL` set, entries are shared between server processes. Otherwise each process keeps up to 1,000 entries and drops the oldest first.
- **If Redis fails:** requests continue without it. After a failure, Redis is left alone for 30 seconds so an outage does not slow down every request.

## Evaluation

### What is measured
| Metric | How it is computed |
|---|---|
| Precision@3, Recall@3 | Retrieval only, top 3 chunks. Precision is the share of those chunks from an expected document. Recall is the share of expected documents found |
| Context relevance | Average share of the question's key words found in each of the top 3 chunks. Averaged over the questions that have an expected document |
| Answer rate | Share of cases where the assistant gave a verified answer |
| Answer relevance | Share of the question's key words that the reply mentions |
| Faithfulness (groundedness) | Share of the reply's key words that appear in the cited sources |
| Correctness | Word-overlap F1 between the reply and the reference answer |
| Abstention accuracy | For cases the knowledge base cannot answer: share correctly declined |
| Escalation accuracy | For cases where sources conflict: share correctly sent to review |
| Unsupported answers | Verified answers that fail the faithfulness or correctness check |

Relevance, faithfulness and correctness are averaged over the questions the assistant answered. Declined questions are not scored, because a declined question has no answer to score. The answer rate and abstention accuracy cover them.

Each case gets one label: `good`, `weak_retrieval`, `missed_answer`, `unsupported_answer`, `blocked_unsupported` (the AI made something up and the checks sent it to review), `correct_abstention`, `correct_escalation`, or `failed`.

**Failures.** If the AI does not answer, or its answer cannot be read, the question is labelled `failed` and is not scored. It is counted in `summary.failed` and its `error` says why. An outage therefore never looks like a correct refusal. After 3 failures in a row the remaining questions are not sent to the AI. The search scores are still measured, because search does not need the AI. A run on an empty knowledge base is refused with `409`.

**Limitations of these metrics.** Context relevance, answer relevance, faithfulness and correctness are word-overlap measures. They run offline, free and repeatably. They also undercount an accurate answer that paraphrases the source. The `unsupported_answer` label therefore means "a verified answer with low word overlap", not "a proven wrong answer". Reading the examples in the report is the way to tell which is which. An LLM-as-judge evaluator (for example RAGAS) would be more accurate, but it costs a model call per metric. It is the next step, and the dataset and runner are ready for it.

### Latest run (`evaluation/reports/latest.md`)
Run on the sample knowledge base with the configured Gemini model. This run used the first version of the dataset (13 cases), before the two `hard_paraphrase` cases were added. Its report also counted the three declined questions as 0 for relevance and faithfulness. The table below leaves them out, as the evaluator does now, so those two values are higher than in `latest.md`:

| Metric | Result |
|---|---|
| Precision@3 | 0.57 |
| Recall@3 | 1.00 |
| Answer rate | 0.62 (8 of 13) |
| Relevance | 0.65 |
| Faithfulness | 0.74 |
| Correctness (word F1) | 0.55 |
| Abstention accuracy | 1.00 (3 of 3 unanswerable questions declined) |
| Escalation accuracy | 1.00 (conflicting refund policy escalated) |
| Labels | 4 good, 4 unsupported_answer, 1 missed_answer, 1 correct_escalation, 3 correct_abstention |

What the examples show:
- **Good answer:** "How do I reset my password?" is answered from the FAQ, with the expiry time and the spam-folder step, and cites `faq_orders_and_accounts.md`.
- **Weak retrieval:** none of these 13 cases missed an expected document within the top 3. The two cases added since then do: "Is Bitcoin OK for checkout?" shares no words with the product guide that answers it (see `evaluation/reports/examples.md`). Precision is lower because the top 3 often include chunks from documents that are not expected for that question, such as the payments guide for an order-tracking question.
- **Unsupported answers:** the four `unsupported_answer` cases are accurate replies that paraphrase the source. Their word overlap is below the threshold, so they are counted as unverified. This is the limitation described above.
- **Conflicting information:** for "What is the refund window?", the assistant reports that one source says 14 days and the other 30 days, and asks for human review.
- **Unsupported question:** "Do you give free flights to Paris with every order?" gets `insufficient_evidence` and no invented answer.

The full per-case table is in `evaluation/reports/latest.md`.

## Observability

Every ticket analysis, grounded reply and evaluation question writes one trace to the `llm_traces` table. The Request traces page shows them. **Test connection** calls are not traced. Each trace contains these steps, with the start time and duration of each:
- **Retrieval:** a fingerprint of the query (not the text), the rewritten query length, cache hit or miss, passages searched, index version and filters
- **Rerank:** every passage kept, with its document, keyword, vector and rerank scores, and whether it was given to the AI and cited
- **Tool:** the name of each tool the AI used during ticket analysis
- **Generation:** the provider and model that answered, input and output tokens, cost, and any failed tries before the answer
- **Totals:** latency, status, prompt version, tokens, estimated cost, and the error if one occurred
- **Quality scores:** relevance and faithfulness for every grounded reply. Evaluation questions also get precision, recall, correctness and the label

**Traces and logs never hold the prompt sent, the ticket text, the customer's name or email, or any API key.** Tests check this. Only error messages written by this app are stored. For any other error, such as a database error, only its type is kept.

Cost is estimated only for models listed in `LLM_PRICING_JSON`, and each call is priced at the model that answered it. Prompt caching discounts are not included. Add your provider's current prices there. Without them, cost fields stay empty rather than guessed. `GET /api/llm/metrics` totals everything recorded.

## Reliability and guardrails

- **Timeouts:** every AI provider call has a timeout (`LLM_TIMEOUT_SECONDS`).
- **Retries:** a failed call is retried with a doubling wait, up to `LLM_MAX_RETRIES` times. Errors that retrying cannot fix, such as a wrong API key or an unknown model, are not retried. No retry starts after `LLM_RETRY_BUDGET_SECONDS`, so with the default settings one AI step takes about 105 seconds at most: 45, plus one last call of 30, plus the fallback's 30.
- **Fallback:** if the main model still fails, the call goes to the backup model chosen on the AI providers page, or else to `FALLBACK_LLM_PROVIDER` with its key from `.env`. The ticket text is then sent to that provider. The trace records which one answered.
- **Provider failure:** if everything fails, the assist endpoint returns `needs_review` and asks for a manual answer. The ticket endpoints return `502` with the cause in plain words (wrong API key, unknown model, no credit, no connection). The provider's own error text is never shown or logged.
- **Invalid output:** a malformed or incomplete JSON reply is retried once. If it still fails, the status is `needs_review`.
- **Rate limiting:** routes that call an AI provider, and search, together allow `RATE_LIMIT_PER_MINUTE` requests per client address. Extra requests get `429` with `Retry-After`. With Redis the count is shared between server processes. If Redis fails, each process counts for itself.
- **Streaming:** the Grounded replies page uses `/assist/stream`. It shows each step while the AI works (searching, writing), then the reply word by word, but only after the checks pass. Unverified drafts are never streamed as answers, so tokens are not shown while the model is still writing.
- **Batching:** uploaded documents are embedded in batches.
- **Secrets:** API keys are stored encrypted, never logged, and shown only masked. For a failed provider call only the error type and status are logged.

## Changes to Phase 1

- `get_ai_provider` now returns the provider wrapped with retries and fallback. Code that calls the provider directly still works, through `.primary`.
- Ticket analysis (`/analyze`) keeps the same prompt and output checks. Each analysis now also writes a trace.
- The knowledge base upload now also embeds each chunk. Chunks uploaded before this change are embedded by `scripts/seed_knowledge.py`.

## Design choices and what was not used

- **Embeddings:** the default embedder is local and offline (`LocalHashingEmbedder`). It hashes words and word pairs into a 512-number vector, so it needs no API key and costs nothing. It works well for the sample documents, but it is not a neural model and will miss some paraphrases. A provider embedding model can be added by implementing the same `Embedder` interface.
- **Vector store:** vectors are stored as JSON in PostgreSQL and searched in memory. This is simple and fast enough for a few thousand chunks. Qdrant or pgvector would be the next step for a larger knowledge base.
- **Orchestration:** the pipeline is plain Python. A framework such as LangChain was not needed for this flow, and the plain code is easier to test and to check.
- **Tracing:** traces are stored in our database, not in Langfuse. This keeps the data in-house and needs no extra account. Langfuse could be added by exporting the same trace records.
- **Evaluation library:** the metrics are our own word-overlap measures, so the evaluation runs offline and can be repeated exactly. RAGAS is the next step, as described above.
- **Redis:** optional. Without `REDIS_URL` the app uses in-process memory. The tests cover the Redis code with `fakeredis`, which imitates a server. It has not been run against a real Redis server.
- **Anthropic:** implemented in `app/integrations/anthropic_client.py` with the official `anthropic` SDK. It sends tools as `input_schema`, groups tool results into one user message, and sends Claude's own reply (including thinking blocks) back unchanged between tool rounds. The SDK's own retries are turned off, because `ResilientProvider` already retries and falls back. Requests turn on Anthropic's server-side fallback (`fallbacks: "default"`), so if Claude declines a request for policy reasons the API retries it on a suitable model in the same call. A final refusal is treated as a provider error. Tests use a fake SDK client (`tests/test_anthropic_client.py`), so they make no paid calls. It has not yet been run against the live API.

## Demo scenarios

Each required scenario is covered by an automated test, and can be reproduced against a running server with the sample documents loaded.

| Scenario | How to reproduce | Test |
|---|---|---|
| 1. Answer found | Create ticket "I cannot process a payment, my card is declined" and call `/assist` | `test_answer_with_citations_is_verified` |
| 2. Multiple sources | Ticket "I was charged twice and want my money back" | `test_multiple_sources_are_both_cited` |
| 3. No answer | Ticket "Do you give free flights to Paris?" | `test_no_relevant_knowledge_abstains_and_does_not_invent_an_answer` |
| 4. Conflicting information | Ask "What is the refund window for a delivered item?" | `test_conflicting_sources_are_flagged_not_chosen`, and the evaluation case `refund-window-conflict` |
| 5. Provider failure | Set `FALLBACK_LLM_PROVIDER` and break the primary key, or rely on the retry tests | `test_fallback_answers_when_the_primary_keeps_failing`, `test_provider_failure_returns_a_safe_error_without_leaking_details` |
| 6. Invalid model output | Any malformed JSON reply | `test_malformed_output_is_retried_once_and_then_accepted`, `test_missing_required_fields_are_detected` |

## Known limitations
- The local embedder is lexical-style, not neural (see Design choices).
- Vector search is brute force over all chunks, which is fine for a small knowledge base.
- Streaming sends a verified reply after it is complete, not token by token.
- Without Redis, rate limits and the cache are per server process.
- The support check compares words and figures, not meaning. It can miss a false statement made of words from the source, and it can send a correct reply to review. An agent still has to approve every reply.
- Nobody is notified of an escalation. Agents check the escalated list.
- The evaluation metrics are word-overlap proxies. Read the examples before drawing conclusions from the scores.
- Search misses questions that share no words with the document. The two `hard_paraphrase` evaluation cases show this.
