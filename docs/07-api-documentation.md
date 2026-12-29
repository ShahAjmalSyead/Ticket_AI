# 7. API Documentation

Previous: [Functional documentation](06-functional-documentation.md) | [Documentation home](README.md) | Next: [Database documentation](08-database-documentation.md)

## Basics

| | |
|---|---|
| Base URL in development | `http://127.0.0.1:8000` |
| Format | JSON. Document upload uses `multipart/form-data` |
| Authentication | `POST /api/auth/login` returns `access_token`. Send it as `Authorization: Bearer <token>`. All endpoints except login, register and first-admin need it. See [Accounts and roles](#accounts-and-roles) |
| Interactive pages | `/docs` and `/redoc` |
| Machine-readable description | `/openapi.json` |

The responses below come from the running application, using sample data and a simulated AI service. `...` marks shortened text or lists. The times come from a test database; PostgreSQL also returns a time zone offset.

### Common errors

These apply to every endpoint and are not repeated below.

| Status | When | Body |
|---|---|---|
| `401` | Not signed in, or the sign-in expired | `{"detail": "Sign in to continue"}` |
| `403` | Your role may not do this | For example `{"detail": "Only administrators can do this"}` |
| `404` | It does not exist, or the ticket is not yours to see | `{"detail": "Ticket 999 not found"}` |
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
| PATCH | [`/api/knowledge/documents/{document_id}`](#patch-apiknowledgedocumentsdocument_id) | Update a document |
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
| GET | [`/api/llm/pricing`](#get-apillmpricing) | List model prices |
| PUT | [`/api/llm/pricing`](#put-apillmpricing) | Add or change a price |
| DELETE | [`/api/llm/pricing/{price_id}`](#delete-apillmpricingprice_id) | Remove a price |
| GET | [`/api/llm/pricing/predict`](#get-apillmpricingpredict) | Predict a cost |
| GET | [`/api/llm/traces`](#get-apillmtraces) | List traces |
| GET | [`/api/llm/traces/{trace_id}`](#get-apillmtracestrace_id) | Get one trace |
| GET | [`/api/llm/metrics`](#get-apillmmetrics) | Usage totals |
| GET | [`/api/llm/prompts`](#get-apillmprompts) | Prompt versions |
| POST | [`/api/evaluations/run`](#post-apievaluationsrun) | Run the evaluation |
| GET | [`/api/evaluations/runs`](#get-apievaluationsruns) | List runs |
| GET | [`/api/evaluations/average`](#get-apievaluationsaverage) | Average of all runs |
| GET | [`/api/evaluations/runs/{run_id}`](#get-apievaluationsrunsrun_id) | Get one run |

## Accounts and roles

Who may use what is listed in [Security](11-security.md#authentication-and-authorization).

| Endpoint | Role | Purpose |
|---|---|---|
| `POST /api/auth/register` | Anyone | Create a customer account. It can never create staff |
| `POST /api/auth/login` | Anyone | Sign in with `email` and `password`. The optional `portal` (`customer` or `staff`) refuses the other kind of account with `403` |
| `GET` and `POST /api/auth/first-admin` | Anyone on the computer that runs the app | Whether there is no admin yet, and creating the first one. `403` once there is one |
| `GET /api/auth/me` | Signed in | Your own account |
| `POST /api/auth/staff` | Admin | Create an `admin` or `support_agent` account. `is_active: false` makes it inactive |
| `GET /api/admin/users` | Admin | All accounts. `?role=` filters. `can_manage` tells whether you may change the account |
| `PATCH /api/admin/users/{id}` | Admin | Change `full_name`, `email`, `password`, `role` or `is_active`. `409` for your own role or access, or an email in use |
| `DELETE /api/admin/users/{id}` | Admin | Delete an account. Its tickets and messages stay. `409` for your own account |
| `GET /api/admin/dashboard` | Admin | Ticket statistics, agent workflow statistics (`workflows`), workload of each agent, latest activity |
| `PUT /api/admin/tickets/{id}/assignment` | Admin | `{"agent_id": 3}` assigns, `{"agent_id": null}` takes back |
| `GET /api/overview` | Signed in | Average time to the first response, your tickets that need attention, and for staff the AI drafts waiting for review. Covers the same tickets as `GET /api/tickets` |
| `GET /api/agent/dashboard` | Agent | Your own workload and performance |
| `POST /api/agent/tickets/{id}/accept` | Agent | Accept a ticket assigned to you. Open becomes In Progress |
| `GET` and `POST /api/tickets/{id}/messages` | Ticket access | The conversation. Closed tickets refuse new messages with `409` |
| `GET /api/tickets/{id}/timeline` | Ticket access | What changed and when. Customers see only creation and status changes |
| `GET` and `POST /api/tickets/{id}/notes` | Staff with ticket access | Internal notes |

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

Changes only the fields you send. Accepts the fields of [POST /api/tickets](#post-apitickets), and `status`: `Open`, `In Progress`, `Under Review`, `Needs Information`, `Resolved` or `Closed`. Fields set to `null` are ignored.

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
  "created_at": "2026-12-22T13:00:33.162560",
  "updated_at": "2026-12-22T13:00:35.082952"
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
    "index_version": "6-6-16-1797926433127025",
    "filters": {
      "category": "Billing",
      "document_type": null
    }
  },
  "prompt_version": "grounded_support@v1",
  "provider": "demo-ai",
  "model": "demo-model",
  "trace_id": 4,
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
  "created_at": "2026-12-22T13:00:35.942402",
  "reviewed_at": "2026-12-22T13:00:55.133614"
}
```

`status` is `pending`, `approved`, `rejected` or `superseded`.

### POST /api/tickets/{ticket_id}/replies/{reply_id}/approve

Records the text the agent approved. It reaches the customer only with `send_to_customer`, as a message on the ticket from the signed-in person.

| Field | Type | Required | Rules |
|---|---|---|---|
| `agent_name` | string | Yes | 1 to 100 characters |
| `final_response` | string | Yes | 1 to 10,000 characters |
| `send_to_customer` | boolean | No | Default `false`. `409` on a closed ticket |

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

## Agent workflow

For staff who may open the ticket. How it works is in [Agent workflow](16-agent-workflow.md).

| Endpoint | Purpose |
|---|---|
| `POST /api/workflows/tickets/{ticket_id}` | Start a run and wait until it pauses or ends |
| `POST /api/workflows/tickets/{ticket_id}/stream` | The same as server-sent events: `log` for each step, then `done` or `error` |
| `GET /api/workflows/{run_id}` | Status, sources, analysis, plan, approvals, log, and the `report` once it is finished |
| `GET /api/workflows/{run_id}/report` | Only the final report. `409` while the run is not finished |
| `GET /api/workflows/{run_id}/events` | Only the log: each step with agent, event and time. No prompts or ticket text |
| `GET /api/workflows/{run_id}/approvals` | Every plan of the run: `pending`, `approved`, `rejected` or `changes_requested`, who decided and when. The `id` is the plan version. `proposed_actions` is only kept for the newest plan |
| `POST /api/workflows/{run_id}/approvals/{approval_id}` | Decide on that plan: `decision` and `note` as below. `404` if there is no such plan, `409` if it is already decided |
| `POST /api/workflows/{run_id}/decision` | `decision` is `approve`, `reject` or `request_changes` (needs a `note`). `plan_version` is the version you read; `409` if there is a newer one |
| `POST /api/workflows/{run_id}/continue` | Continue a run that has `can_continue: true`. `409` if it cannot be continued, or if another request is working on it |

### MCP tool server

For support agents and administrators.

| Endpoint | Purpose |
|---|---|
| `GET /api/mcp/tools` | Each tool with `purpose`, `role`, `read_only`, `requires_approval` and `retryable`. It cannot call them |
| `GET /api/mcp/health` | Connects to the server and lets it read from the support system. Always `200`; `status` is `ok` or `problem` |

`error` in the health answer is a code: `not_configured` (no token in `.env`), `unavailable` (server not running, or
wrong token), `timeout`, or for example `backend_401` (the server's own account cannot sign in).

### Names in the project specification

The specification suggests names and allows the existing ones. This is how they match:

| Suggested | In this project |
|---|---|
| `POST /api/agent-runs` | `POST /api/workflows/tickets/{ticket_id}` |
| `GET /api/agent-runs/{run_id}` and `/report`, `/events`, `/approvals` | `GET /api/workflows/{run_id}` and the same endings |
| `POST /api/agent-runs/{run_id}/approvals/{approval_id}` | `POST /api/workflows/{run_id}/approvals/{approval_id}` |
| `GET /api/mcp/tools`, `GET /api/mcp/health` | The same |
| `POST` and `GET /api/customer/tickets`, `GET /api/customer/tickets/{id}` | `POST` and `GET /api/tickets`, `GET /api/tickets/{id}`. For a customer they only ever use that customer's own tickets |
| `GET /api/tickets/{ticket_id}/history` | All runs and internal notes of a ticket |

## Knowledge base

### POST /api/knowledge/documents

Uploads one file and makes it searchable. **Rate limited**, because it calls Gemini. Send `multipart/form-data`:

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
  "created_at": "2026-12-22T13:00:33.127025",
  "updated_at": null
}
```

| Error | When | Example |
|---|---|---|
| `409` | A stored document has the same text | `This document is already in the knowledge base, as 'Refund policy'` |
| `413` | Larger than 5 MB | `The file is larger than 5 MB` |
| `415` | Other file type | `Unsupported file type '.docx'. Use PDF, TXT or MD.` |
| `422` | Empty, unreadable, not UTF-8, or password-protected | `No readable text was found in the file` |
| `502`, `503` | Gemini (`502`) or ChromaDB (`503`) did not answer. Nothing was saved | `The document was not saved. ...` |

### GET /api/knowledge/documents

**Response `200`:** a list of document objects, as above.

### PATCH /api/knowledge/documents/{document_id}

Changes a document. **Rate limited.** The form fields are the same as for the upload, but all are optional: fields that are not sent stay as they are. With a `file`, the text is replaced. The document keeps its ID. **Response `200`:** the document. **Errors:** `404`, and those of the upload.

### DELETE /api/knowledge/documents/{document_id}

Deletes the document, its passages and their vectors. **Response `204`**. **Errors:** `404`, `503`.

### POST /api/knowledge/search

Searches the documents by meaning and by keywords. **Rate limited.** The question is sent to Gemini to get its vector.

| Field | Type | Required | Rules |
|---|---|---|---|
| `query` | string | Yes | 1 to 2,000 characters |
| `top_k` | integer | No | 1 to 20, default 5 |
| `category` | string | No | As for upload |
| `document_type` | string | No | As for upload |
| `document_id` | integer | No | Search only this document |

```json
{ "query": "card declined", "top_k": 1 }
```

**Response `200`:**

```json
{
  "query": "card declined",
  "rewritten_query": "card declin",
  "cache_hit": false,
  "semantic": true,
  "results": [
    {
      "chunk_id": 14,
      "document_id": 6,
      "title": "Payments and billing troubleshooting",
      "filename": "troubleshooting_payments.md",
      "document_type": "Troubleshooting",
      "category": "Billing",
      "chunk_index": 0,
      "rerank_score": 0.47,
      "coverage": 1.0,
      "keyword_score": 5.6483,
      "vector_score": 0.7412,
      "excerpt": "# Troubleshooting Guide: Payments and Billing ## Payment fails with \"card declined\" 1. Ask the customer to check that the card number, expiry date, an..."
    }
  ]
}
```

The numbers are only an example. `rerank_score` (0 to 1) is the combined strength. Passages that may be used as a source come first, then the highest score. `vector_score` is the similarity in meaning; it is `0` when the passage is not among the 20 closest. `semantic` is `false` when only keywords could be used. `coverage` is the share of the question's key words found in the passage. **Errors:** `429`.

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
      "created_at": "2026-12-22T13:00:33.272792",
      "updated_at": "2026-12-22T13:00:33.272797"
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

Sends one short message. It saves no settings, only a [trace](#get-apillmtraces) with the tokens and cost. **Rate limited.** Use one of these:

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
  "latency_ms": 354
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
  "created_at": "2026-12-22T13:00:33.272792",
  "updated_at": "2026-12-22T13:00:34.209028"
}
```

`key_source` tells where the key comes from: `model` (its own), `provider` (shared) or `none`.

## Model prices

All prices are in USD per 1 million tokens. [Section 6.11](06-functional-documentation.md#611-cost-tracking) explains how costs are calculated.

### GET /api/llm/pricing

Lists every saved price. **Response `200`**, shortened to one entry:

```json
[
  {
    "id": 9,
    "provider": "anthropic",
    "model": "claude-opus-5-5",
    "input_per_million": 4.0,
    "output_per_million": 20.0,
    "currency": "USD",
    "updated_at": "2026-12-22T00:00:00"
  },
  "..."
]
```

Prices from `LLM_PRICING_JSON` follow at the end. For these, `id`, `provider` and `updated_at` are `null`.

### PUT /api/llm/pricing

Adds the price of a model, or replaces the saved one. Costs that are already recorded do not change.

| Field | Type | Required | Rules |
|---|---|---|---|
| `provider` | string | Yes | The `slug` of a [provider](#get-apillmproviders), for example `openai` |
| `model` | string | Yes | The exact model ID, up to 100 characters |
| `input_per_million` | number | Yes | 0 to 100,000 |
| `output_per_million` | number | Yes | 0 to 100,000 |
| `currency` | string | No | Only `USD` |

```json
{ "provider": "demo-ai", "model": "demo-model", "input_per_million": 0.5, "output_per_million": 1.5 }
```

**Response `200`:**

```json
{
  "id": 10,
  "provider": "demo-ai",
  "model": "demo-model",
  "input_per_million": 0.5,
  "output_per_million": 1.5,
  "currency": "USD",
  "updated_at": "2026-12-22T13:00:34.190562"
}
```

**Errors:** `422` for invalid values or an unknown provider.

### DELETE /api/llm/pricing/{price_id}

Removes a price. New requests to this model then have no cost. **Response `204`**, without a body. **Errors:** `404`.

### GET /api/llm/pricing/predict

Calculates what future requests would cost. It sends nothing to an AI.

| Query parameter | Type | Default | Description |
|---|---|---|---|
| `input_tokens` | integer | Required | Input tokens of one request |
| `output_tokens` | integer | Required | Output tokens of one request |
| `requests` | integer | 1 | Number of requests |
| `provider`, `model` | string | The model in use | Give both, or neither |

**Response `200`** for `?input_tokens=1500&output_tokens=300&requests=1000`. The costs are for all requests together, and `null` when the model has no price:

```json
{
  "provider": "demo-ai",
  "model": "demo-model",
  "requests": 1000,
  "input_tokens": 1500,
  "output_tokens": 300,
  "input_per_million": 0.5,
  "output_per_million": 1.5,
  "input_cost": 0.75,
  "output_cost": 0.45,
  "total_cost": 1.2,
  "currency": "USD"
}
```

**Errors:** `422`.

## Support chatbot

### POST /api/chat

Asks the assistant. Every signed-in person can use it, and it only sees what that person may open.

| Field | Type | Required | Rule |
|---|---|---|---|
| `message` | string | Yes | 1 to 2000 characters |
| `history` | list | No | Up to 20 earlier messages: `{"role": "user" or "assistant", "text": "..."}` |

**Response `200`:**

```json
{
  "reply": "I prepared a ticket for you. Please check it and confirm.",
  "sources": [],
  "proposal": {
    "action": "create_ticket",
    "ticket_id": null,
    "subject": "Card payment declined",
    "text": "My card payment was declined at checkout.",
    "status": null
  }
}
```

`proposal` is `null`, or a change that is **not made yet**. `action` is `create_ticket`, `send_message`, `set_status` or
`add_note`. To make it, call the normal endpoint with the same sign-in.

**Errors:** `401`, `403` for the tool server's account, `422`, `429` too many requests, `502` the AI is not available.

## Traces, metrics and prompts

### GET /api/llm/traces

Lists recorded AI requests, newest first.

| Query parameter | Type | Default | Description |
|---|---|---|---|
| `ticket_id` | integer | - | Only this ticket |
| `operation` | string | - | `analyze`, `assist`, `chat`, `workflow`, `evaluation` or `connection_test` |
| `status` | string | - | `ok`, `answered`, `needs_review`, `insufficient_evidence`, `invalid_output` or `error` |
| `prompt_version` | string | - | For example `grounded_support@v1` |
| `limit` | integer | 50 | 1 to 200 |
| `offset` | integer | 0 | Traces to skip |

**Response `200`** for `?operation=assist&limit=1`:

```json
[
  {
    "id": 6,
    "operation": "assist",
    "ticket_id": 3,
    "status": "insufficient_evidence",
    "provider": "demo-ai",
    "model": "demo-model",
    "prompt_version": "grounded_support@v1",
    "latency_ms": 380.61,
    "input_tokens": 294,
    "output_tokens": 160,
    "usage_estimated": false,
    "input_cost": 0.000147,
    "output_cost": 0.00024,
    "estimated_cost": 0.000387,
    "error_type": null,
    "error_message": null,
    "created_at": "2026-12-22T13:00:36.389208"
  }
]
```

### GET /api/llm/traces/{trace_id}

One request with its scores and steps. **Errors:** `404`. **Response `200`:**

```json
{
  "id": 4,
  "operation": "assist",
  "ticket_id": 2,
  "status": "answered",
  "provider": "demo-ai",
  "model": "demo-model",
  "prompt_version": "grounded_support@v1",
  "latency_ms": 363.06,
  "input_tokens": 982,
  "output_tokens": 160,
  "usage_estimated": false,
  "input_cost": 0.000491,
  "output_cost": 0.00024,
  "estimated_cost": 0.000731,
  "error_type": null,
  "error_message": null,
  "created_at": "2026-12-22T13:00:35.514053",
  "scores": {
    "relevance": 0.2,
    "faithfulness": 0.7857
  },
  "spans": [
    {
      "name": "retrieval",
      "started_ms": 0.01,
      "latency_ms": 5.28,
      "query_fingerprint": "abb46db8f4b08d34",
      "rewritten_query_terms": 6,
      "cache_hit": false,
      "chunks_searched": 9,
      "candidates": 4,
      "index_version": "6-6-16-1797926433127025",
      "filters": {
        "category": "Billing",
        "document_type": null
      }
    },
    {
      "name": "rerank",
      "started_ms": 5.29,
      "latency_ms": 0.19,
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
      "started_ms": 5.54,
      "latency_ms": 356.76,
      "provider": "demo-ai",
      "model": "demo-model",
      "input_tokens": 982,
      "output_tokens": 160,
      "usage": "reported",
      "input_cost": 0.000491,
      "output_cost": 0.00024,
      "estimated_cost": 0.000731,
      "input_per_million": 0.5,
      "output_per_million": 1.5
    }
  ]
}
```

### GET /api/llm/metrics

Totals over all recorded requests. **Response `200`:**

```json
{
  "requests": 6,
  "ai_calls": 7,
  "errors": 1,
  "error_rate": 0.1667,
  "average_latency_ms": 453.69,
  "p95_latency_ms": 759.73,
  "input_tokens": 2687,
  "output_tokens": 630,
  "input_cost": 0.001341,
  "output_cost": 0.000939,
  "estimated_cost": 0.00228,
  "calls_without_price": 1,
  "calls_with_estimated_tokens": 0,
  "currency": "USD",
  "requests_with_cost_data": 4,
  "retrieval_cache_hit_rate": 0.0,
  "by_status": {
    "ok": 2,
    "error": 1,
    "answered": 2,
    "insufficient_evidence": 1
  },
  "by_prompt_version": {
    "none": 2,
    "ticket_analysis@v1": 1,
    "grounded_support@v1": 3
  },
  "by_provider": {
    "demo-ai": {
      "provider": "demo-ai",
      "requests": 6,
      "errors": 1,
      "average_latency_ms": 453.69,
      "input_tokens": 2687,
      "output_tokens": 630,
      "input_cost": 0.001341,
      "output_cost": 0.000939,
      "estimated_cost": 0.00228,
      "calls_without_price": 1,
      "calls_with_estimated_tokens": 0
    }
  },
  "by_model": {
    "demo-ai/demo-model": {
      "provider": "demo-ai",
      "model": "demo-model",
      "requests": 6,
      "errors": 1,
      "average_latency_ms": 453.69,
      "input_tokens": 2687,
      "output_tokens": 630,
      "input_cost": 0.001341,
      "output_cost": 0.000939,
      "estimated_cost": 0.00228,
      "calls_without_price": 1,
      "calls_with_estimated_tokens": 0
    }
  }
}
```

`ai_calls` also counts tool rounds, retries and the backup. The groups `by_provider` and `by_model` count each AI call for the model that answered it.

| Field | Meaning |
|---|---|
| `input_cost`, `output_cost` | Cost of the input and output tokens in USD |
| `estimated_cost` | Both together. `null` when no call had a price |
| `calls_without_price` | AI calls that are missing from the costs, because their model had no price |
| `calls_with_estimated_tokens` | AI calls whose tokens the provider did not report |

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

### GET /api/evaluations/average

The average over all stored runs. **Response `200`:**

| Field | Meaning |
|---|---|
| `runs` | Number of runs |
| `summary` | The same fields as in a run, over all questions of all runs |

### GET /api/evaluations/runs/{run_id}

**Errors:** `404`. **Response `200`**, shortened to one question. The scores are from a simulated AI and only show the format:

```json
{
  "run_id": 1,
  "dataset": "rag_eval_v2",
  "created_at": "2026-12-22T13:01:01.307190",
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
      "trace_id": 7,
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
