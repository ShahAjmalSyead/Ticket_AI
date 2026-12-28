# 6. Functional Documentation

Previous: [Project structure](05-project-structure.md) | [Documentation home](README.md) | Next: [API documentation](07-api-documentation.md)

This document explains what each feature does and how it works inside. For steps to follow on screen, see the [User guide](10-user-guide.md).

| Section | Page in the application |
|---|---|
| [6.1 Ticket management](#61-ticket-management) | All tickets, New ticket |
| [6.2 AI ticket analysis](#62-ai-ticket-analysis) | Ticket analysis |
| [6.3 Grounded replies](#63-grounded-replies) | Grounded replies |
| [6.4 Agent review](#64-agent-review) | Grounded replies |
| [6.5 Escalation](#65-escalation) | All tickets |
| [6.6 Knowledge base](#66-knowledge-base) | Documents, Search |
| [6.7 AI provider management](#67-ai-provider-management) | AI providers |
| [6.8 Evaluation](#68-evaluation) | Evaluation |
| [6.9 Traces and usage metrics](#69-traces-and-usage-metrics) | Request traces, Usage metrics |
| [6.10 Reliability](#610-reliability) | None: works in the background |
| [6.11 Cost tracking](#611-cost-tracking) | Usage metrics, Request traces, AI providers |
| [6.12 Support chatbot](#612-support-chatbot) | Support chat |
| [6.13 Admin dashboard](#613-admin-dashboard) | Overview |

## 6.1 Ticket management

| | |
|---|---|
| **What it does** | Creates, lists, shows, changes and deletes customer tickets |
| **Why** | Every other feature works on a ticket |
| **Input** | Customer name, email, subject, description |
| **Output** | A ticket with an ID, a status and times |
| **Code** | `app/api/tickets.py`, `ticket_service.py`, `ticket_repository.py` |
| **API** | [Tickets](07-api-documentation.md#tickets) |

**How it works.** A new ticket has the status `Open`. An agent can set it to `In Progress`, `Under Review`, `Needs Information`, `Resolved` or `Closed`, in any order. `Under Review` means someone is checking the ticket; `Needs Information` means the team is waiting for the customer to reply. Customers see the status of their own tickets. The AI never changes the status. Deleting a ticket also deletes its reply drafts and cannot be undone. Its traces stay, because they hold no customer text.

**Workflow:** New ticket → Create ticket → analyze it, or draft a reply → change the status as work proceeds.

## 6.2 AI ticket analysis

| | |
|---|---|
| **What it does** | Classifies a ticket and writes a first draft |
| **Why** | Saves reading and sorting time |
| **Input** | The ticket's subject and description |
| **Output** | Category, priority, sentiment, summary, "needs a person", first draft. Saved on the ticket |
| **Code** | `analysis_service.py`, `llm_service.py`, `support_tools.py`, `prompts.py` |
| **API** | `POST /api/tickets/{id}/analyze` |

| Field | Possible values |
|---|---|
| Category | Technical, Billing, Account, General |
| Priority | Low, Medium, High, Critical |
| Sentiment | Positive, Neutral, Negative |

**How it works**

1. The prompt `ticket_analysis@v1` is filled with the subject and description.
2. The AI may use two tools, for up to three rounds:
   - `lookup_ticket` reads another ticket. It returns no customer name or email.
   - `search_knowledge` returns up to three passages from the company documents.
3. The AI must answer with JSON. Missing or unexpected values are refused, and the API returns `502`.
4. The result replaces the ticket's previous analysis. If anything fails, the previous one is kept.
5. A Critical ticket, or one where the AI asks for a person, is [escalated](#65-escalation).

The **first draft is not checked** against the company documents. The pages say so and point to grounded replies.

**Workflow:** Ticket analysis → choose a ticket → Analyze with AI → read the result.

## 6.3 Grounded replies

| | |
|---|---|
| **What it does** | Drafts a reply that uses only company documents, with citations |
| **Why** | Stops invented answers from reaching customers |
| **Input** | A ticket. Through the API, also an optional document category and type |
| **Output** | A draft with a status, sources, reasons for review and an AI assessment |
| **Code** | `grounded_assist_service.py`, `retrieval.py`, `text_metrics.py`, `prompts.py` |
| **API** | `POST /api/tickets/{id}/assist` and `/assist/stream` |

**How it works**

1. **Search.** The subject and description are used to [search the documents](#how-search-works). The best passages are kept (`RETRIEVAL_TOP_K`, 4 by default).
2. **Evidence check.** A passage counts as a source if it is close enough in meaning (`EMBEDDING_MIN_SIMILARITY`), even when it shares no word with the ticket. It also counts if it holds at least 20% of the ticket's key words, and at least two of them (or the only one, if the ticket has just one). Whether the sources really answer the ticket is decided by the AI and the checks below.
3. **Writing.** The AI gets the ticket and the numbered sources, using the prompt `grounded_support@v1`. It must answer in JSON and mark sources as `[S1]`, `[S2]`. Unreadable JSON is asked for once more.
4. **Checks.** The reply is verified only if all of these are true:
   - at least one passage counted as a source, and the AI says the sources answer the ticket
   - the sources do not disagree
   - it cites at least one source, and no source it was not given
   - every figure (amount, date, version) is in a cited source or in the ticket
   - at least 40% of its key words are in the cited sources
   - the AI's confidence is not low
5. **Saving.** The draft is saved for [review](#64-agent-review), and a trace is recorded.

The AI is also asked when no source was found, because its category, priority and summary are still useful. Its reply text is then discarded.

**Status of a draft**

| Status | On the page | Meaning | `suggested_response` | `unverified_draft` |
|---|---|---|---|---|
| `answered` | Answered with sources | Passed every check | The reply | Empty |
| `needs_review` | Needs human review | A check failed, the answer was unreadable, or the AI was unavailable | Empty | The reply, if there is one |
| `insufficient_evidence` | Not in knowledge base | The documents do not answer the ticket | A fixed note to the agent, not a reply | Empty |

The checks compare words and figures, not meaning. They can miss a false statement made from words in the source, and can send a correct reply to review. An agent must still read every reply.

**Streaming.** The page shows the current step (searching, writing). The reply text appears only after the checks have passed.

**Workflow:** Grounded replies → choose a ticket → Draft grounded reply → read the reply and its sources → review.

## 6.4 Agent review

| | |
|---|---|
| **What it does** | Records what an agent decided about each draft |
| **Why** | A person must approve everything a customer receives |
| **Input** | Agent name, and the final text (approve) or an optional note (reject) |
| **Output** | The draft marked approved or rejected, with name and time |
| **Code** | `reply_review_service.py`, `reply_repository.py`, `app/api/replies.py` |
| **API** | [Reply review](07-api-documentation.md#reply-review) |

```mermaid
stateDiagram-v2
    [*] --> pending: draft created
    pending --> approved: agent approves
    pending --> rejected: agent rejects
    pending --> superseded: a newer draft is created
    approved --> [*]
    rejected --> [*]
    superseded --> [*]
```

- Each draft is reviewed once. If two agents act at the same moment, only the first decision is saved.
- The original AI draft is kept next to the approved text.
- The fixed "could not find a confident answer" note cannot be approved. The agent must write a reply.
- **Approve and send to customer** also puts the text in the conversation on the ticket. **Approve only** records the decision and sends nothing.
- The agent's name is typed in, so it is not proof of who reviewed the draft.

## 6.5 Escalation

| | |
|---|---|
| **What it does** | Puts a ticket on a list that needs a person |
| **Why** | Urgent or unclear cases must not get lost |
| **Input** | Automatic, or a reason typed by an agent |
| **Output** | The time and reason on the ticket, and an "Escalated" label |
| **Code** | `Ticket.escalate` in `app/models/ticket.py`, `ticket_service.py` |
| **API** | `POST` and `DELETE /api/tickets/{id}/escalation`, `GET /api/tickets?escalated=true` |

A ticket is escalated when:

- the AI rates it Critical, or asks for a person, in an analysis or a grounded reply
- a grounded reply is `needs_review` or `insufficient_evidence`
- an agent escalates it

A ticket that is already waiting keeps its first reason. It stays on the list until an agent marks it as handled. **Nobody is notified**, so someone has to check the list.

## 6.6 Knowledge base

| | |
|---|---|
| **What it does** | Stores company documents and searches them |
| **Why** | Grounded replies need trusted sources |
| **Input** | A PDF, TXT or Markdown file up to 5 MB, a title, a type and a category |
| **Output** | Searchable passages |
| **Code** | `knowledge_service.py`, `text_extraction.py`, `chunking.py`, `gemini_embedder.py`, `vector_repository.py`, `retrieval.py` |
| **API** | [Knowledge base](07-api-documentation.md#knowledge-base) |

**Document types:** FAQ, Troubleshooting, Policy, Product Doc, Resolved Ticket.
**Categories:** Technical, Billing, Account, General.

### How an upload works

```mermaid
flowchart LR
    A["File"] --> B["Read the text"] --> C["Split into passages<br/>up to 800 characters,<br/>100 overlapping"] --> D["Gemini creates a vector<br/>for each passage"] --> E[("ChromaDB: vectors<br/>PostgreSQL: text")]
```

Text files must be UTF-8. Password-protected PDFs and files without readable text, such as scanned pages, are refused.

- **All or nothing.** If Gemini or ChromaDB fails, the document is not saved and the page says why.
- **No duplicates.** A file with the same text as a stored document is refused, whatever its name. The search also shows the same text only once.
- **Update** replaces the file, the details, or both. The document keeps its ID, and only changed passages get new vectors.
- **Delete** removes the passages and their vectors.

### How search works

1. **Rewrite the query.** Common words are removed and word endings are trimmed, so "charged" and "charge" match. Related words are added from a fixed list, for example "payment" for "charged".
2. **Filter** by category and document type, if chosen.
3. **Search by meaning.** Gemini turns the original question into a vector, and ChromaDB returns the 20 closest passages. Those below `EMBEDDING_MIN_SIMILARITY` do not count.
4. **Search by keywords** (BM25), with the rewritten query.
5. **Combine.** The strength of the meaning counts for 80% and the strength of the shared words for 20%. A passage needs only one of the two.
6. **Return** the best passages, those that may be used as a source first, each with its document.

If Gemini or ChromaDB does not answer, the search uses keywords only. The Search page and the trace then say so, and the result is not cached.

On 15 questions that use other words than the documents, this search has the right passage in the top four every time; the earlier search managed 9. See [the comparison](../evaluation/reports/retrieval_comparison.md).

**Known limit:** a question about something else can still be slightly similar to a passage. The AI then gets passages that do not answer it, and has to decline.

### Search cache

| Data | Cached? |
|---|---|
| Search results | Yes, for `CACHE_TTL_SECONDS` (5 minutes by default) |
| AI replies and analyses | No |
| Ticket text, customer details, API keys | Never. The question is only part of a hashed key |

Any upload, update or deletion changes the cache key, so outdated results are not used. The cache is in the server's memory (up to 1,000 entries), or in Redis when `REDIS_URL` is set.

## 6.7 AI provider management

| | |
|---|---|
| **What it does** | Saves AI models and keys, and chooses which one is used |
| **Why** | Change the provider without editing files or restarting |
| **Input** | Provider, API key, model ID |
| **Output** | A saved model that can be tested, used, set as backup, or deleted |
| **Code** | `llm_config_service.py`, `llm_config_repository.py`, `encryption.py`, `integrations/factory.py` |
| **API** | [AI providers and models](07-api-documentation.md#ai-providers-and-models) |

**Which model answers?**

```mermaid
flowchart TD
    A["AI request"] --> B{"Is a saved model in use?"}
    B -->|yes| C["Use that model"]
    B -->|no| D["Use LLM_PROVIDER<br/>and its key from .env"]
    C --> E{"Still failing after retries?"}
    D --> E
    E -->|no| F["Answer"]
    E -->|yes| G{"Is a backup set?"}
    G -->|yes| H["Try the backup"]
    G -->|no| I["Report the error"]
```

The backup is the saved model marked as backup or, without one, `FALLBACK_LLM_PROVIDER` from `.env`.

**Rules**

- Four providers are built in: OpenAI, Gemini, Groq and Anthropic Claude. The page offers the first three. Claude, and any OpenAI-compatible service, can be added [through the API](07-api-documentation.md#ai-providers-and-models), and then appear on the page.
- One model is in use, and at most one is the backup. The model in use cannot be deleted or be its own backup.
- A provider can have one key shared by its models, and a model can have its own.
- A saved key is only sent to the address it was saved for. Changing an address means entering the key again.
- The model must support tool calling, because ticket analysis uses it. **Test** checks this with one short message.
- On the page, saving tests the connection first. If it fails, the user can still save. The first working model is put in use at once.

A service whose API is unlike OpenAI's, Gemini's and Anthropic's needs a new client class in `app/integrations/`, registered in `factory.py`.

## 6.8 Evaluation

| | |
|---|---|
| **What it does** | Asks 15 fixed questions and scores the search and the answers |
| **Why** | Shows whether a change of model, prompt or documents made answers better or worse |
| **Input** | `evaluation/datasets/rag_eval.json` and the current knowledge base |
| **Output** | A stored run with a summary and a result for each question |
| **Code** | `evaluation_service.py`, `text_metrics.py`, `app/api/evaluations.py` |
| **API** | [Evaluation](07-api-documentation.md#evaluation) |

The page shows only the overall average of all runs and refreshes itself every 15 seconds. Single runs stay stored and can be read through the API. A run makes at least one AI call per question, so it can cost money. The scores, labels and latest results are explained in [Testing](12-testing.md#evaluating-answer-quality).

## 6.9 Traces and usage metrics

| | |
|---|---|
| **What it does** | Records every analysis, grounded reply, chat answer, workflow AI call and evaluation question |
| **Why** | Finds the cause of errors, slow answers and high cost |
| **Input** | Automatic |
| **Output** | One trace per request, and totals |
| **Code** | `tracing.py`, `metrics_service.py`, `trace_repository.py` |
| **API** | [Traces, metrics and prompts](07-api-documentation.md#traces-metrics-and-prompts) |

| Step in a trace | What is recorded |
|---|---|
| Retrieval | Passages searched and kept, filters, whether the cache was used, whether search by meaning was available, a fingerprint of the query |
| Ranking | Each passage's document and scores, and whether it was given to the AI and cited |
| Tool call | The name of the tool |
| AI answer | Provider, model, tokens, cost, and failed tries |

- **Never recorded:** prompts sent, ticket text, customer names or emails, API keys.
- **Cost** needs a price for the model, see [6.11](#611-cost-tracking).
- **Quality scores** (relevance and faithfulness) are added to grounded replies. They compare words, not meaning.
- **Test** on the AI providers page is recorded too, because it also uses tokens.

**Prompt versions.** Each trace and draft records the prompt version, for example `grounded_support@v1`. To change a prompt, add a new version in `prompts.py` and select it in `ACTIVE_VERSIONS`. Never edit an existing version; a test checks this.

## 6.10 Reliability

| Protection | How it works | Setting |
|---|---|---|
| Timeout | Each AI call has a time limit | `LLM_TIMEOUT_SECONDS` (30) |
| Retries | Failed calls are repeated, with a doubling wait. Errors that cannot improve, such as a wrong key, are not | `LLM_MAX_RETRIES` (2), `LLM_RETRY_BACKOFF_SECONDS` (0.5) |
| Time budget | No retry starts after this time | `LLM_RETRY_BUDGET_SECONDS` (45) |
| Backup model | Used when the main model still fails | Page, or `FALLBACK_LLM_PROVIDER` |
| Rate limit | Limits the AI and search requests of each client address | `RATE_LIMIT_PER_MINUTE` (30) |
| Redis outage | The application continues without Redis and tries it again after 30 seconds | - |

With the default settings, one AI step takes about 105 seconds at most: 45, plus one last call of 30, plus 30 for the backup. An analysis can have several steps.

When every provider fails, ticket analysis returns `502` with a clear reason, and a grounded reply returns `needs_review` and asks for a manual answer.

## 6.11 Cost tracking

| | |
|---|---|
| **What it does** | Calculates the cost of every AI call, adds up the totals, and predicts future costs |
| **Why** | Shows what the AI costs, and which model is cheaper |
| **Input** | Tokens from the AI provider, and the price of the model |
| **Output** | Input cost, output cost and total cost in USD |
| **Code** | `app/services/pricing.py`, `app/api/pricing.py`, `pricing_repository.py`, `tracing.py`, `metrics_service.py` |
| **API** | [Model prices](07-api-documentation.md#model-prices) |

```mermaid
flowchart TD
    A["AI call answered"] --> B{"Did the provider<br/>report the tokens?"}
    B -->|yes| C["Use its numbers"]
    B -->|no| D["Estimate them,<br/>marked as estimated"]
    C --> E{"Is there a price for this<br/>provider and model?"}
    D --> E
    E -->|yes| F["Calculate the cost"]
    E -->|no| G["Pricing unavailable"]
    F --> H["Save tokens, price and cost<br/>in the trace"]
    G --> H
```

**Calculation**

```text
Input cost  = input tokens  / 1,000,000 x input price
Output cost = output tokens / 1,000,000 x output price
Total cost  = input cost + output cost
```

| Model | Tokens in / out | Price in / out | Input cost | Output cost | Total |
|---|---|---|---|---|---|
| OpenAI `gpt-6.2-sol` | 1,500 / 400 | $2.00 / $10.00 | $0.003000 | $0.004000 | $0.007000 |
| Gemini `gemini-3.5-flash-lite` | 2,000 / 600 | $0.30 / $2.50 | $0.000600 | $0.001500 | $0.002100 |
| Groq `openai/gpt-oss-120b` | 10,000 / 1,000 | $0.33 / $0.71 | $0.003300 | $0.000710 | $0.004010 |

**Rules**

- **The model that answered counts.** After switching models, the next request uses the new model's price. If the backup answers, its price is used. A request with several AI calls prices each call separately.
- **Prices are data, not code.** They are in the table `model_prices` and are changed with **Set price** on the AI providers page. A new model needs no code change. Some prices are entered at the start, read from the providers' price pages on December 22, 2026. Check them, because the application does not update prices by itself.
- **No price, no cost.** The page shows "Pricing unavailable", never a guess. Such calls are left out of the totals, and the page says how many there are.
- **History stays correct.** The price and cost are saved with each call. A later price change affects new requests only.
- **Missing token counts** are estimated as one token for every four characters, and marked as estimated.

**Limits**

- Discounts for cached input, batch or long-context rates, and taxes are not included. The provider's bill is the exact amount.
- A call that failed has no cost, because the provider's error does not report tokens. The bill can still include it.
- Requests from before this feature have no split into input and output cost.
- A model saved with its own base URL uses the price of its provider.

## 6.12 Support chatbot

| | |
|---|---|
| **What it does** | Answers questions about tickets and help documents, and prepares changes |
| **Who** | Every signed-in person. What it can see depends on the role |
| **Code** | `chat_service.py`, `app/api/chat.py`, `prompts.py` |
| **API** | [POST /api/chat](07-api-documentation.md#support-chatbot) |

| | Customer | Support agent | Administrator |
|---|---|---|---|
| Tickets it can read | Their own | Assigned to them | All |
| Internal notes, priority, workflow runs | No | Yes | Yes |
| Documents it can search | FAQ and Product Doc | All | All |
| Changes it can prepare | New ticket, message to support | Status, internal note | Status, internal note |

- **It cannot change anything.** It prepares one change, the page shows it, and the person presses the button or
  **Cancel**. The page then calls the normal endpoint, which checks the permissions again.
- **The tools decide what it can see, not the prompt.** Each tool uses the permissions of the person who is chatting.
  So a trick question cannot open somebody else's ticket.
- **Limits:** 3 rounds of tools for each answer, 2000 characters for each message, the last 20 messages, and the
  same rate limit as the other AI features.
- **Privacy:** email addresses, long numbers and passwords are removed before text goes to the AI. The conversation
  is not stored on the server. The trace holds numbers and tool names only.
- **An FAQ or Product Doc can be quoted to customers.** Upload internal documents as another type.

## 6.13 Admin dashboard

| Part | Numbers | Source |
|---|---|---|
| Tickets | Totals, status, priority, category, new per day, work of each agent | `tickets` table |
| AI agent workflow | Runs by status, decisions, time to finish, tool calls and how many worked | `workflow_runs` table |
| AI usage | Requests, failures, speed, tokens and cost of all AI features | `llm_traces` table |

Runs that finished before these numbers were added count in the totals. Their decisions and tool calls are added when somebody
opens the run on the **Agent workflow** page.
