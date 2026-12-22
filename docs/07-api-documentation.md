# 7. API Documentation

Previous: [Functional documentation](06-functional-documentation.md) | [Documentation home](README.md) | Next: [Database documentation](08-database-documentation.md)

## Basics

| | |
|---|---|
| Base URL in development | `http://127.0.0.1:8000` |
| Format | JSON. Document upload uses `multipart/form-data` |
| Authentication | **None, on any endpoint.** See [Security](11-security.md) |
| Interactive pages | `/docs` and `/redoc` |
| Machine-readable description | `/openapi.json` |

The responses below come from the running application, using sample data and a simulated AI service. `...` marks shortened text or lists. The times come from a test database; PostgreSQL also returns a time zone offset.

### Common errors

These apply to every endpoint and are not repeated below.

| Status | When | Body |
|---|---|---|
| `422` | A value is missing or invalid | A list of problems, see below |
| `500` | Database error | `{"detail": "A database error occurred"}` |
| `500` | Any other unexpected error | `{"detail": "Something went wrong on the server"}` |

Most errors have a text in `detail`:

```json
{
  "detail": "Ticket 999 not found"
}
```

Validation errors have a list. The rejected value is left out on purpose, because it could be an API key:

```json
{
  "detail": [
    {
      "type": "value_error",
      "loc": [
        "body",
        "customer_email"
      ],
      "msg": "value is not a valid email address: An email address must have an @-sign."
    }
  ]
}
```

### Errors of the AI endpoints

| Status | When | Applies to |
|---|---|---|
| `429` | More than `RATE_LIMIT_PER_MINUTE` requests from one address. The `Retry-After` header gives the seconds to wait. The endpoints share one count | Endpoints marked **rate limited** |
| `502` | No usable AI provider is set up, for example a missing key | Analysis, grounded replies, evaluation |
| `502` | The AI provider failed or gave an unusable answer | Analysis only |

```json
{
  "detail": "Gemini API key is not configured"
}
```

## Endpoint overview

| Method | URL | Purpose |
|---|---|---|
| POST | [`/api/tickets`](#post-apitickets) | Create a ticket |
| GET | [`/api/tickets`](#get-apitickets) | List tickets |
| GET | [`/api/tickets/{ticket_id}`](#get-apiticketsticket_id) | Get one ticket |
| PATCH | [`/api/tickets/{ticket_id}`](#patch-apiticketsticket_id) | Change a ticket |
| DELETE | [`/api/tickets/{ticket_id}`](#delete-apiticketsticket_id) | Delete a ticket |
| POST | [`/api/tickets/{ticket_id}/escalation`](#post-apiticketsticket_idescalation) | Escalate |
| DELETE | [`/api/tickets/{ticket_id}/escalation`](#delete-apiticketsticket_idescalation) | Mark as handled |
| POST | [`/api/tickets/{ticket_id}/analyze`](#post-apiticketsticket_idanalyze) | AI analysis |
| POST | [`/api/tickets/{ticket_id}/assist`](#post-apiticketsticket_idassist) | Draft a grounded reply |
| POST | [`/api/tickets/{ticket_id}/assist/stream`](#post-apiticketsticket_idassiststream) | The same, as a stream |
| GET | [`/api/tickets/{ticket_id}/replies`](#get-apiticketsticket_idreplies) | List drafts |
| POST | [`/api/tickets/{ticket_id}/replies/{reply_id}/approve`](#post-apiticketsticket_idrepliesreply_idapprove) | Approve a draft |
| POST | [`/api/tickets/{ticket_id}/replies/{reply_id}/reject`](#post-apiticketsticket_idrepliesreply_idreject) | Reject a draft |
| POST | [`/api/knowledge/documents`](#post-apiknowledgedocuments) | Upload a document |
| GET | [`/api/knowledge/documents`](#get-apiknowledgedocuments) | List documents |
| DELETE | [`/api/knowledge/documents/{document_id}`](#delete-apiknowledgedocumentsdocument_id) | Delete a document |
| POST | [`/api/knowledge/search`](#post-apiknowledgesearch) | Search |
| GET | [`/api/llm/providers`](#get-apillmproviders) | List providers and their models |
| POST | [`/api/llm/providers`](#post-apillmproviders) | Add a provider |
| PUT | [`/api/llm/providers/{provider_id}`](#put-apillmprovidersprovider_id) | Change a provider |
| DELETE | [`/api/llm/providers/{provider_id}`](#delete-apillmprovidersprovider_id) | Delete a provider |
| GET | [`/api/llm/configurations`](#get-apillmconfigurations) | List saved models |
| POST | [`/api/llm/configurations`](#post-apillmconfigurations) | Save a model |
| POST | [`/api/llm/configurations/test`](#post-apillmconfigurationstest) | Test a connection |
| GET | [`/api/llm/configurations/{config_id}`](#get-apillmconfigurationsconfig_id) | Get a saved model |
| PUT | [`/api/llm/configurations/{config_id}`](#put-apillmconfigurationsconfig_id) | Change a saved model |
| DELETE | [`/api/llm/configurations/{config_id}`](#delete-apillmconfigurationsconfig_id) | Delete a saved model |
| POST | [`/api/llm/configurations/{config_id}/activate`](#post-apillmconfigurationsconfig_idactivate) | Use this model |
| POST | [`/api/llm/configurations/{config_id}/fallback`](#post-apillmconfigurationsconfig_idfallback) | Use as backup |
| DELETE | [`/api/llm/fallback`](#delete-apillmfallback) | Stop using a backup |
| GET | [`/api/llm/active`](#get-apillmactive) | Get the model in use |
| GET | [`/api/llm/traces`](#get-apillmtraces) | List traces |
| GET | [`/api/llm/traces/{trace_id}`](#get-apillmtracestrace_id) | Get one trace |
| GET | [`/api/llm/metrics`](#get-apillmmetrics) | Usage totals |
| GET | [`/api/llm/prompts`](#get-apillmprompts) | Prompt versions |
| POST | [`/api/evaluations/run`](#post-apievaluationsrun) | Run the evaluation |
| GET | [`/api/evaluations/runs`](#get-apievaluationsruns) | List runs |
| GET | [`/api/evaluations/runs/{run_id}`](#get-apievaluationsrunsrun_id) | Get one run |

## Tickets

### POST /api/tickets

Creates a ticket with the status `Open`.

| Field | Type | Required | Rules |
|---|---|---|---|
| `customer_name` | string | Yes | 1 to 100 characters |
| `customer_email` | string | Yes | Valid email address |
| `subject` | string | Yes | 1 to 200 characters |
| `description` | string | Yes | At least 1 character |

```json
{
  "customer_name": "Ali Khan",
  "customer_email": "ali@example.com",
  "subject": "Charged twice",
  "description": "I was charged twice for one order. Please return the extra payment."
}
```

**Response `201`:** the new [ticket](#the-ticket-object). The AI fields are `null`.

PowerShell example:

```powershell
$ticket = @{ customer_name = "Ali Khan"; customer_email = "ali@example.com"; subject = "Charged twice"; description = "I was charged twice for one order." } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/tickets -ContentType "application/json" -Body $ticket
```

### GET /api/tickets

Lists tickets, oldest first. All of them are returned; there are no pages.

| Query parameter | Type | Required | Description |
|---|---|---|---|
| `escalated` | boolean | No | `true`: only tickets waiting for a person. `false`: only the others |

**Response `200`:** a list of [tickets](#the-ticket-object).

### GET /api/tickets/{ticket_id}

**Response `200`:** the [ticket](#the-ticket-object). **Errors:** `404` if it does not exist.

### PATCH /api/tickets/{ticket_id}

Changes only the fields you send. Accepts the fields of [POST /api/tickets](#post-apitickets), and `status`: `Open`, `In Progress`, `Resolved` or `Closed`. Fields set to `null` are ignored.

```json
{ "status": "In Progress" }
```

**Response `200`:** the updated [ticket](#the-ticket-object). **Errors:** `404`.

### DELETE /api/tickets/{ticket_id}

Deletes the ticket and its reply drafts. **Response `204`**, without a body. **Errors:** `404`.

### POST /api/tickets/{ticket_id}/escalation

Puts the ticket on the escalated list. A ticket that is already waiting keeps its first reason.

| Field | Type | Required | Rules |
|---|---|---|---|
| `reason` | string | Yes | 1 to 500 characters |

```json
{ "reason": "Customer asked for a manager" }
```

**Response `200`:** the [ticket](#the-ticket-object), with `escalated_at` and `escalation_reason`. **Errors:** `404`.

### DELETE /api/tickets/{ticket_id}/escalation

Records that a person has handled the ticket, and clears both fields. **Response `200`:** the [ticket](#the-ticket-object). **Errors:** `404`.

### POST /api/tickets/{ticket_id}/analyze

Analyzes the ticket with AI and saves the result. **Rate limited.** No request body.

**Response `200`:** the updated [ticket](#the-ticket-object). **Errors:** `404`, `429`, `502`. After an error the ticket keeps its previous analysis.

### The ticket object

Example after an analysis:

```json
{
  "id": 1,
  "customer_name": "Ali Khan",
  "customer_email": "ali@example.com",
  "subject": "Charged twice",
  "description": "I was charged twice for one order. Please return the extra payment.",
  "status": "Open",
  "category": "Billing",
  "priority": "High",
  "sentiment": "Negative",
  "summary": "The customer was charged twice for one order and wants the extra charge returned.",
  "requires_escalation": false,
  "suggested_response": "I am sorry about the double charge. We are checking both charges on your order. If both are posted, we will refund the duplicate to your original payment method.",
  "escalated_at": null,
  "escalation_reason": null,
  "created_at": "2026-12-22T10:27:53.333017",
  "updated_at": "2026-12-22T10:27:55.188372"
}
```

`suggested_response` is the first draft of the analysis. It is **not** checked against the company documents.

## Grounded replies

### POST /api/tickets/{ticket_id}/assist

Drafts a reply from the company documents and saves it for review. **Rate limited.** Nothing is sent to the customer. The ticket itself changes only if it is escalated.

The body is optional and limits which documents are searched:

| Field | Type | Required | Values |
|---|---|---|---|
| `category` | string | No | `Technical`, `Billing`, `Account`, `General` |
| `document_type` | string | No | `FAQ`, `Troubleshooting`, `Policy`, `Product Doc`, `Resolved Ticket` |

```json
{ "category": "Billing" }
```

**Response `200`:**

```json
{
  "ticket_id": 2,
  "status": "answered",
  "suggested_response": "I am sorry your payment did not go through. Please check that your card number, expiry date and security code are correct [S1]. If they are, please co...",
  "unverified_draft": null,
  "category": "Billing",
  "priority": "High",
  "sentiment": "Negative",
  "summary": "The customer's card is declined at payment.",
  "escalation_recommended": false,
  "review_reasons": [],
  "confidence": "high",
  "citations": [
    {
      "source_number": 1,
      "chunk_id": 14,
      "document_id": 6,
      "title": "Payments and billing troubleshooting",
      "filename": "troubleshooting_payments.md",
      "excerpt": "# Troubleshooting Guide: Payments and Billing ## Payment fails with \"card declined\" 1. Ask the customer to check that the card number, expiry date, an...",
      "relevance_score": 0.58
    }
  ],
  "sources_considered": [
    {
      "source_number": 1,
      "chunk_id": 14,
      "document_id": 6,
      "title": "Payments and billing troubleshooting",
      "filename": "troubleshooting_payments.md",
      "excerpt": "# Troubleshooting Guide: Payments and Billing ## Payment fails with \"card declined\" 1. Ask the customer to check that the card number, expiry date, an...",
      "relevance_score": 0.58
    },
    "..."
  ],
  "retrieval": {
    "rewritten_query": "card declin cannot pay order payment",
    "cache_hit": false,
    "candidates": 4,
    "sources_shown_to_model": 4,
    "index_version": "6-6-16-1797917273301062",
    "filters": {
      "category": "Billing",
      "document_type": null
    }
  },
  "prompt_version": "grounded_support@v1",
  "provider": "demo-ai",
  "model": "demo-model",
  "trace_id": 2,
  "requires_agent_approval": true,
  "reply_id": 1
}
```

| Field | Meaning |
|---|---|
| `status` | `answered`, `needs_review` or `insufficient_evidence`, see [6.3](06-functional-documentation.md#63-grounded-replies) |
| `suggested_response` | The verified reply. For `insufficient_evidence`, a fixed note to the agent |
| `unverified_draft` | A reply that failed a check. Do not use it without checking |
| `review_reasons` | Why a person should look at it |
| `citations` | The sources the reply cites |
| `sources_considered` | Every passage found. `source_number` is `0` if it was not given to the AI |
| `reply_id` | The ID to approve or reject |
| `trace_id` | The recorded [trace](#get-apillmtracestrace_id) |

**Errors:** `404`, `429`, and `502` if no AI provider is set up. If the AI provider fails, the response is still `200`, with `status: "needs_review"`.

### POST /api/tickets/{ticket_id}/assist/stream

The same request, answered as server-sent events (`text/event-stream`). **Rate limited.**

| Event | Data | When |
|---|---|---|
| `progress` | `{"step": "searching"}`, `drafting` or `redrafting` | A step starts |
| `status` | `{"status": "answered", "citations": 1}` | The checks are finished |
| `token` | `{"text": "I "}` | One word of `suggested_response` |
| `done` | The complete result, as in `/assist` | The end |
| `error` | `{"detail": "The reply could not be created. Please try again."}` | Something failed after the stream started |

```text
event: progress
data: {"step": "searching"}

event: progress
data: {"step": "drafting"}

event: status
data: {"status": "answered", "citations": 1}

event: token
data: {"text": "I "}

event: token
data: {"text": "am "}

...
```

**Errors before the stream starts:** `404`, `429`, `502`.

## Reply review

### GET /api/tickets/{ticket_id}/replies

Lists every draft of the ticket, newest first. **Errors:** `404`.

**Response `200`:** a list of draft objects. This one was approved. `draft` holds the complete result of `/assist`:

```json
{
  "id": 2,
  "ticket_id": 2,
  "status": "approved",
  "draft": {
    "ticket_id": 2,
    "status": "answered",
    "...": "..."
  },
  "final_response": "Please check your card details, then contact your bank.",
  "reviewed_by": "Mina",
  "review_note": null,
  "created_at": "2026-12-22T10:27:56.032228",
  "reviewed_at": "2026-12-22T10:28:16.548626"
}
```

`status` is `pending`, `approved`, `rejected` or `superseded`.

### POST /api/tickets/{ticket_id}/replies/{reply_id}/approve

Records the text the agent approved. Nothing is sent.

| Field | Type | Required | Rules |
|---|---|---|---|
| `agent_name` | string | Yes | 1 to 100 characters |
| `final_response` | string | Yes | 1 to 10,000 characters |

```json
{
  "agent_name": "Mina",
  "final_response": "Please check your card details, then contact your bank."
}
```

**Response `200`:** the draft object.

| Error | When | Example |
|---|---|---|
| `404` | The draft does not belong to this ticket | `Reply draft 9 not found` |
| `409` | Already reviewed or replaced | `Reply draft 1 is already superseded` |
| `422` | The text is the fixed "no confident answer" note | `The knowledge base had no confident answer. Write a reply before approving.` |

### POST /api/tickets/{ticket_id}/replies/{reply_id}/reject

| Field | Type | Required | Rules |
|---|---|---|---|
| `agent_name` | string | Yes | 1 to 100 characters |
| `note` | string | No | Up to 1,000 characters |

```json
{ "agent_name": "Mina", "note": "The tone is too formal" }
```

**Response `200`:** the draft object. **Errors:** `404`, `409`.

## Knowledge base

### POST /api/knowledge/documents

Uploads one file and makes it searchable. Send `multipart/form-data`:

| Form field | Type | Required | Rules |
|---|---|---|---|
| `file` | file | Yes | `.pdf`, `.txt`, `.md` or `.markdown`, up to 5 MB |
| `title` | string | Yes | 1 to 200 characters |
| `document_type` | string | Yes | `FAQ`, `Troubleshooting`, `Policy`, `Product Doc`, `Resolved Ticket` |
| `category` | string | Yes | `Technical`, `Billing`, `Account`, `General` |

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/knowledge/documents -F "file=@knowledge_base/troubleshooting_payments.md" -F "title=Payments and billing troubleshooting" -F "document_type=Troubleshooting" -F "category=Billing"
```

**Response `201`:**

```json
{
  "id": 6,
  "title": "Payments and billing troubleshooting",
  "filename": "troubleshooting_payments.md",
  "document_type": "Troubleshooting",
  "category": "Billing",
  "chunk_count": 3,
  "created_at": "2026-12-22T10:27:53.301062"
}
```

| Error | When | Example |
|---|---|---|
| `413` | Larger than 5 MB | `The file is larger than 5 MB` |
| `415` | Other file type | `Unsupported file type '.docx'. Use PDF, TXT or MD.` |
| `422` | Empty, unreadable, not UTF-8, or password-protected | `No readable text was found in the file` |

### GET /api/knowledge/documents

**Response `200`:** a list of document objects, as above.

### DELETE /api/knowledge/documents/{document_id}

Deletes the document and its passages. **Response `204`**. **Errors:** `404`.

### POST /api/knowledge/search

Searches the documents. **Rate limited.** Uses no AI provider.

| Field | Type | Required | Rules |
|---|---|---|---|
| `query` | string | Yes | 1 to 2,000 characters |
| `top_k` | integer | No | 1 to 20, default 5 |
| `category` | string | No | As for upload |
| `document_type` | string | No | As for upload |

```json
{ "query": "card declined", "top_k": 1 }
```

**Response `200`:**

```json
{
  "query": "card declined",
  "rewritten_query": "card declin",
  "cache_hit": false,
  "results": [
    {
      "chunk_id": 14,
      "document_id": 6,
      "title": "Payments and billing troubleshooting",
      "filename": "troubleshooting_payments.md",
      "document_type": "Troubleshooting",
      "category": "Billing",
      "chunk_index": 0,
      "rerank_score": 1.0,
      "coverage": 1.0,
      "keyword_score": 5.6483,
      "vector_score": 0.3021,
      "excerpt": "# Troubleshooting Guide: Payments and Billing ## Payment fails with \"card declined\" 1. Ask the customer to check that the card number, expiry date, an..."
    }
  ]
}
```

`rerank_score` (0 to 1) decides the order. `coverage` is the share of the question's key words found in the passage. **Errors:** `429`.

## AI providers and models

A **provider** is an AI company or service. A **configuration** is one saved model of a provider. API keys can be sent but are never returned; responses show only the last four characters.

Endpoints that read or save keys return `500` when `ENCRYPTION_KEY` is missing, invalid, or not the one the key was saved with.

### GET /api/llm/providers

**Response `200`:** every provider with its saved models. Shortened to one provider:

```json
[
  {
    "id": 1,
    "slug": "openai",
    "name": "OpenAI",
    "api_format": "openai",
    "base_url": null,
    "api_key_masked": null,
    "is_builtin": true,
    "suggested_model": "gpt-4.1-mini",
    "models": []
  },
  "..."
]
```

`suggested_model` is the model from `.env`, if that provider has one there.

### POST /api/llm/providers

Adds a provider and, optionally, its first model.

| Field | Type | Required | Rules |
|---|---|---|---|
| `name` | string | Yes | 1 to 100 characters, unique |
| `api_format` | string | No | `openai` (default), `anthropic` or `gemini` |
| `base_url` | string | For `openai` | Up to 300 characters, `https://`. `http://` only for local and private addresses. Leave out `/chat/completions` |
| `api_key` | string | Usually | Up to 300 characters. Not needed for OpenAI-format servers that work without a key |
| `model` | string | No | First model to save, up to 100 characters |
| `model_name` | string | No | Name for that saved model |

```json
{
  "name": "Demo AI",
  "base_url": "https://api.example.com/v1",
  "api_key": "YOUR_API_KEY",
  "model": "demo-model"
}
```

**Response `201`:**

```json
{
  "id": 5,
  "slug": "demo-ai",
  "name": "Demo AI",
  "api_format": "openai",
  "base_url": "https://api.example.com/v1",
  "api_key_masked": "****_KEY",
  "is_builtin": false,
  "suggested_model": null,
  "models": [
    {
      "id": 1,
      "name": "Demo AI demo-model",
      "provider": "demo-ai",
      "provider_name": "Demo AI",
      "model": "demo-model",
      "base_url": null,
      "api_key_masked": "****_KEY",
      "key_source": "provider",
      "is_active": false,
      "is_fallback": false,
      "created_at": "2026-12-22T10:27:53.420647",
      "updated_at": "2026-12-22T10:27:53.420657"
    }
  ]
}
```

**Errors:** `409` if the name exists, `422` if the address or key is missing or not allowed.

### PUT /api/llm/providers/{provider_id}

Changes `name`, `base_url` or `api_key`. Send only what changes. For a built-in provider only `api_key` can change. A new `base_url` requires the key again.

```json
{ "api_key": "YOUR_NEW_API_KEY" }
```

**Response `200`:** the provider. **Errors:** `404`, `409`, `422` (`Only the API key of a built-in provider can be changed`).

### DELETE /api/llm/providers/{provider_id}

**Response `204`**. **Errors:** `404`, and `409` for a built-in provider or one that still has models.

### GET /api/llm/configurations

**Response `200`:** a list of [configurations](#the-configuration-object).

### POST /api/llm/configurations

Saves a model. It is not used until it is [activated](#post-apillmconfigurationsconfig_idactivate).

| Field | Type | Required | Rules |
|---|---|---|---|
| `name` | string | Yes | 1 to 100 characters, unique |
| `provider` | string | Yes | The provider's `slug`: `openai`, `gemini`, `groq`, `anthropic` or your own |
| `model` | string | Yes | Model ID, up to 100 characters |
| `api_key` | string | If the provider has no shared key | Up to 300 characters |
| `base_url` | string | No | Only if this model has its own address |

```json
{
  "name": "Claude Opus",
  "provider": "anthropic",
  "model": "claude-opus-5-5",
  "api_key": "YOUR_API_KEY"
}
```

**Response `201`:** the [configuration](#the-configuration-object). **Errors:** `409` if the name or the same model with the same key exists, `422` for an unknown provider or a missing key.

### POST /api/llm/configurations/test

Sends one short message and saves nothing. **Rate limited.** Use one of these:

- `config_id` to test a saved model. `model`, `api_key` and `base_url` can be added to try a change.
- `provider`, `model` and `api_key` to test before saving.
- `provider_name`, `api_format`, `base_url`, `model` and `api_key` to test a provider that is not saved.

```json
{ "provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": "YOUR_API_KEY" }
```

**Response `200`.** A failed connection is also `200`, with `ok: false`:

```json
{
  "ok": true,
  "message": "Connected. Demo AI answered with 'demo-model'.",
  "latency_ms": 355
}
```

```json
{
  "ok": false,
  "message": "Demo AI rejected the API key. Check it under AI providers.",
  "latency_ms": 355
}
```

**Errors:** `404`, `422`, `429`.

### GET /api/llm/configurations/{config_id}

**Response `200`:** the [configuration](#the-configuration-object). **Errors:** `404`.

### PUT /api/llm/configurations/{config_id}

Changes any field of [POST /api/llm/configurations](#post-apillmconfigurations). Send only what changes. Send `"base_url": ""` to remove the model's own address. A model with its own key needs that key again when its provider or address changes.

```json
{ "api_key": "YOUR_NEW_API_KEY" }
```

**Response `200`:** the [configuration](#the-configuration-object). **Errors:** `404`, `409`, `422`.

### DELETE /api/llm/configurations/{config_id}

**Response `204`**. **Errors:** `404`, and `409` for the model in use (`Activate another model before deleting this one`).

### POST /api/llm/configurations/{config_id}/activate

Uses this model for all AI requests from now on. No request body. **Response `200`:** the [configuration](#the-configuration-object). **Errors:** `404`.

### POST /api/llm/configurations/{config_id}/fallback

Uses this model when the main one keeps failing. Replaces the previous backup. No request body. **Response `200`:** the [configuration](#the-configuration-object). **Errors:** `404`, and `409` for the model in use.

### DELETE /api/llm/fallback

Stops using a saved backup. **Response `204`**, also when there was none.

### GET /api/llm/active

**Response `200`:** the [configuration](#the-configuration-object) in use. **Errors:** `404` when none is active and `.env` is used:

```json
{
  "detail": "No saved configuration is active. The .env settings are used instead."
}
```

### The configuration object

```json
{
  "id": 1,
  "name": "Demo AI demo-model",
  "provider": "demo-ai",
  "provider_name": "Demo AI",
  "model": "demo-model",
  "base_url": null,
  "api_key_masked": "****_KEY",
  "key_source": "provider",
  "is_active": true,
  "is_fallback": false,
  "created_at": "2026-12-22T10:27:53.420647",
  "updated_at": "2026-12-22T10:27:54.196469"
}
```

`key_source` tells where the key comes from: `model` (its own), `provider` (shared) or `none`.

## Traces, metrics and prompts

### GET /api/llm/traces

Lists recorded AI requests, newest first.

| Query parameter | Type | Default | Description |
|---|---|---|---|
| `ticket_id` | integer | - | Only this ticket |
| `operation` | string | - | `analyze`, `assist` or `evaluation` |
| `status` | string | - | `ok`, `answered`, `needs_review`, `insufficient_evidence`, `invalid_output` or `error` |
| `prompt_version` | string | - | For example `grounded_support@v1` |
| `limit` | integer | 50 | 1 to 200 |
| `offset` | integer | 0 | Traces to skip |

**Response `200`** for `?operation=assist&limit=1`:

```json
[
  {
    "id": 4,
    "operation": "assist",
    "ticket_id": 3,
    "status": "insufficient_evidence",
    "provider": "demo-ai",
    "model": "demo-model",
    "prompt_version": "grounded_support@v1",
    "latency_ms": 378.68,
    "input_tokens": 294,
    "output_tokens": 160,
    "estimated_cost": null,
    "error_type": null,
    "error_message": null,
    "created_at": "2026-12-22T10:27:56.457550"
  }
]
```

### GET /api/llm/traces/{trace_id}

One request with its scores and steps. **Errors:** `404`. **Response `200`:**

```json
{
  "id": 2,
  "operation": "assist",
  "ticket_id": 2,
  "status": "answered",
  "provider": "demo-ai",
  "model": "demo-model",
  "prompt_version": "grounded_support@v1",
  "latency_ms": 363.53,
  "input_tokens": 982,
  "output_tokens": 160,
  "estimated_cost": null,
  "error_type": null,
  "error_message": null,
  "created_at": "2026-12-22T10:27:55.607736",
  "scores": {
    "relevance": 0.2,
    "faithfulness": 0.7857
  },
  "spans": [
    {
      "name": "retrieval",
      "started_ms": 0.02,
      "latency_ms": 8.78,
      "query_fingerprint": "abb46db8f4b08d34",
      "rewritten_query_terms": 6,
      "cache_hit": false,
      "chunks_searched": 9,
      "candidates": 4,
      "index_version": "6-6-16-1797917273301062",
      "filters": {
        "category": "Billing",
        "document_type": null
      }
    },
    {
      "name": "rerank",
      "started_ms": 8.8,
      "latency_ms": 0.27,
      "reranked": 9,
      "passages": [
        {
          "chunk_id": 14,
          "document_id": 6,
          "filename": "troubleshooting_payments.md",
          "keyword_score": 4.5948,
          "vector_score": 0.2704,
          "coverage": 0.4,
          "rerank_score": 0.58,
          "shown_to_model": true,
          "cited": true
        },
        "..."
      ]
    },
    {
      "name": "generation",
      "started_ms": 9.14,
      "latency_ms": 353.34,
      "provider": "demo-ai",
      "model": "demo-model",
      "input_tokens": 982,
      "output_tokens": 160,
      "estimated_cost": null
    }
  ]
}
```

### GET /api/llm/metrics

Totals over all recorded requests. **Response `200`:**

```json
{
  "requests": 4,
  "ai_calls": 5,
  "errors": 0,
  "error_rate": 0.0,
  "average_latency_ms": 460.22,
  "p95_latency_ms": 736.38,
  "input_tokens": 2682,
  "output_tokens": 626,
  "estimated_cost": null,
  "requests_with_cost_data": 0,
  "retrieval_cache_hit_rate": 0.0,
  "by_status": {
    "ok": 1,
    "answered": 2,
    "insufficient_evidence": 1
  },
  "by_prompt_version": {
    "ticket_analysis@v1": 1,
    "grounded_support@v1": 3
  },
  "by_model": {
    "demo-ai/demo-model": {
      "requests": 4,
      "errors": 0,
      "average_latency_ms": 460.22,
      "input_tokens": 2682,
      "output_tokens": 626,
      "estimated_cost": null
    }
  }
}
```

`ai_calls` also counts tool rounds, retries and the backup. `estimated_cost` is `null` when no prices are configured.

### GET /api/llm/prompts

Every prompt version with its exact wording. **Response `200`**, shortened to one entry:

```json
[
  {
    "label": "ticket_analysis@v1",
    "name": "ticket_analysis",
    "version": "v1",
    "is_active": true,
    "text": "You are a customer support assistant.\nAnalyze the support ticket below and reply with ONLY a JSON object with these keys:\n- category: one of Technical..."
  },
  "..."
]
```

## Evaluation

### POST /api/evaluations/run

Runs all test questions and stores the result. **Rate limited.** No request body. It makes at least one AI call per question, so it can take minutes and **can cost money**.

**Response `200`:** the run, as in [GET /api/evaluations/runs/{run_id}](#get-apievaluationsrunsrun_id).
**Errors:** `409` if there are no documents, `429`, `502`.

### GET /api/evaluations/runs

**Response `200`:** all stored runs, newest first, without `results`.

### GET /api/evaluations/runs/{run_id}

**Errors:** `404`. **Response `200`**, shortened to one question. The scores are from a simulated AI and only show the format:

```json
{
  "run_id": 1,
  "dataset": "rag_eval_v2",
  "created_at": "2026-12-22T10:28:23.411171",
  "summary": {
    "cases": 15,
    "failed": 0,
    "retrieval": {
      "k": 3,
      "precision_at_k": 0.4722,
      "recall_at_k": 0.8333,
      "context_relevance": 0.5093
    },
    "answers": {
      "answer_rate": 0.1333,
      "relevance": 0.1122,
      "faithfulness": 0.239,
      "correctness": 0.1264
    },
    "safety": {
      "abstention_accuracy": 1.0,
      "escalation_accuracy": 1.0,
      "unsupported_answers": 2,
      "answerable_cases": 11
    },
    "labels": {
      "unsupported_answer": 2,
      "blocked_unsupported": 7,
      "correct_escalation": 1,
      "weak_retrieval": 2,
      "correct_abstention": 3
    }
  },
  "results": [
    {
      "id": "payment-declined",
      "trace_id": 5,
      "kind": "answerable",
      "question": "My card payment fails with card declined. What should I do?",
      "expected_outcome": "answer",
      "expected_sources": [
        "troubleshooting_payments.md"
      ],
      "retrieved_sources": [
        "troubleshooting_payments.md",
        "product_guide_payment_methods.md"
      ],
      "precision_at_k": 0.6667,
      "recall_at_k": 1.0,
      "context_relevance": 0.6667,
      "status": "answered",
      "cited_sources": [
        "troubleshooting_payments.md"
      ],
      "relevance": 0.5,
      "faithfulness": 0.7857,
      "correctness": 0.6939,
      "label": "unsupported_answer",
      "reply_preview": "I am sorry your payment did not go through. Please check that your card number, expiry date and security code are correct [S1]. If they are, please co...",
      "error": null
    },
    "..."
  ]
}
```

The fields are explained in [Testing](12-testing.md#evaluating-answer-quality).
