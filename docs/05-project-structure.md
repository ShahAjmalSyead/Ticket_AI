# 5. Project Structure

Previous: [Installation and setup](04-installation-and-setup.md) | [Documentation home](README.md) | Next: [Functional documentation](06-functional-documentation.md)

```text
.
├── app/                    the backend
│   ├── main.py             starts the application
│   ├── api/                API routes
│   ├── agents/             the four agents: supervisor, research, analysis, execution
│   ├── workflows/          connects the agents: graph, shared state, checkpoints
│   ├── mcp_client/         calls the MCP tool server
│   ├── schemas/            request and response shapes
│   ├── services/           business rules and AI logic
│   ├── repositories/       database reads and writes
│   ├── models/             database tables
│   ├── integrations/       AI provider clients
│   └── core/               settings, database, encryption, errors
├── mcp_server/             the MCP tool server, a separate program
├── frontend/               the web pages
│   ├── *.html              one file per page
│   ├── css/app.css         shared styles
│   └── js/                 shared code, and one script per page in js/pages/
├── knowledge_base/         sample company documents
├── evaluation/             test questions, reports and commands
├── scripts/                command-line and CI scripts
├── tests/                  automated tests
│   └── agents/, workflows/, mcp/, permissions/
├── docs/                   this documentation
├── .github/workflows/      continuous integration
├── .env.example            template for the settings file
├── requirements.txt        Python packages
└── pytest.ini              test settings
```

## Where the agent parts are

The agents and the MCP parts are kept apart from the ticket rules. The ticket services never import an agent, and an
agent never writes to the database: it changes a ticket only through the MCP tool server.

The project brief suggests a structure and asks to adapt the existing one. This table shows where each part is:

| Suggested | Here | Note |
|---|---|---|
| `app/api/agent_runs.py`, `approvals.py` | The same | |
| `app/api/customer/`, `support/` | One file per subject in `app/api/` | Customers and staff share many routes, such as tickets and messages. `access.py` checks the role in one place |
| `app/agents/` | The same | |
| `app/workflows/` | The same | |
| `app/mcp_client/client.py` | The same | |
| `app/mcp_client/tool_registry.py` | `mcp_server/catalog.py` | One list for the server and the client, so they cannot disagree |
| `mcp_server/server.py` | The same | |
| `mcp_server/tools/`, `schemas/` | `mcp_server/tools.py`, `catalog.py` | Six small tools fit in one file. The argument types are part of each tool |
| `frontend/customer/`, `support/` | Pages in `frontend/` | Moving them would break saved links. The backend protects the data, not the folder |
| `tests/agents/`, `workflows/`, `mcp/`, `permissions/` | The same | Tests of the older features stay directly in `tests/` |

## `app/main.py`

Creates the FastAPI application. It runs the table setup at startup, turns unexpected errors into safe JSON, connects all routes, and serves `frontend/` at `/`.

## `app/api/`: routes

| File | Purpose | Uses |
|---|---|---|
| `tickets.py` | Tickets, escalation, analysis, grounded replies. Chooses the AI provider for each request | Ticket, analysis, assist and review services |
| `access.py` | The role checks that every protected route uses | User repository |
| `auth.py`, `admin.py`, `agent.py` | Sign-in, staff accounts, and the numbers for each dashboard | Auth, account and dashboard services |
| `messages.py`, `notes.py` | Customer messages, and internal notes for staff | Ticket and note services |
| `chat.py` | The support chatbot | Chat service |
| `agent_runs.py` | Start, read and continue an agent run | Workflow service |
| `approvals.py` | Decide on the plan of a run | Workflow service |
| `mcp.py` | The tool list and the health of the MCP server | `mcp_client/client.py` |
| `replies.py` | List, approve and reject drafts | Reply review service |
| `knowledge.py` | Upload, list, update, delete and search documents | Knowledge service, retriever |
| `llm_config.py` | AI providers and saved models | LLM config service |
| `pricing.py` | Model prices and cost predictions | Pricing repository, `services/pricing.py` |
| `observability.py` | Traces, metrics and prompt versions | Trace repository, metrics service |
| `evaluations.py` | Run and list evaluations | Evaluation service |
| `dependencies.py` | Shared cache, embedder, vector store, retriever and rate limiter | `cache.py`, `gemini_embedder.py`, `vector_repository.py`, `retrieval.py`, `rate_limit.py` |

## `app/agents/`, `app/workflows/` and `app/mcp_client/`: the agent workflow

| File | Purpose |
|---|---|
| `agents/supervisor.py` | The rules that choose the next agent, or stop the run |
| `agents/research.py` | Searches the documents and earlier resolved tickets |
| `agents/analysis.py`, `prompts.py` | Asks the AI for an answer based on the evidence, and the prompts for it |
| `agents/execution.py` | Proposes the changes, waits for a person, then makes the approved changes |
| `agents/events.py` | The log lines the agents write |
| `workflows/graph.py`, `state.py` | Connects the agents, and the state they share |
| `workflows/checkpoints.py` | Saves the progress, so a run can continue after a restart |
| `mcp_client/client.py` | Calls the MCP server, with a time limit and clear errors |

`services/workflow_service.py` starts and resumes runs and saves their result. See [Agent workflow](16-agent-workflow.md).

## `mcp_server/`: the tool server

| File | Purpose |
|---|---|
| `catalog.py` | The list of tools: read or write, approval needed, safe to repeat |
| `tools.py` | What each tool does, and its arguments |
| `server.py` | Offers the tools over MCP and checks the token |
| `backend.py`, `config.py` | Signs in to the backend API, and the server's settings |

## `app/schemas/`: data shapes

| File | Describes |
|---|---|
| `ticket.py` | Tickets, updates and escalation |
| `assist.py` | Grounded replies, citations, and the answer the AI must return |
| `reply.py` | Drafts, approval and rejection |
| `knowledge.py`, `search.py` | Documents, search requests and results |
| `llm_config.py` | Providers and models, with the base URL checks |
| `pricing.py` | Model prices and predictions |
| `trace.py` | Traces and prompt versions |

## `app/services/`: business rules

| File | Purpose |
|---|---|
| `ticket_service.py` | Ticket rules |
| `analysis_service.py` | Analyzes one ticket, saves the result and the trace |
| `llm_service.py` | Conversation with the AI: tool rounds and checking the JSON answer |
| `support_tools.py` | The two tools the AI may use: `lookup_ticket` and `search_knowledge` |
| `prompts.py` | Every prompt, by version |
| `grounded_assist_service.py` | Drafts a reply from sources and checks it |
| `reply_review_service.py` | Saves drafts, records approvals and rejections |
| `knowledge_service.py` | Upload pipeline: read, split, embed, save |
| `text_extraction.py`, `chunking.py` | Read text from files, split it into passages |
| `embeddings.py`, `text_processing.py` | What an embedder must offer, and splitting text into words. The Gemini embedder is `app/integrations/gemini_embedder.py` |
| `retrieval.py` | Combined search by meaning and by keywords |
| `sample_knowledge.py` | Titles and types of the sample documents |
| `llm_config_service.py` | Rules for providers, models and keys |
| `evaluation_service.py`, `text_metrics.py` | Evaluation runs and quality scores |
| `tracing.py`, `metrics_service.py` | Records each AI request, and adds up the totals |
| `pricing.py` | Finds the price of a model, calculates costs, estimates missing token counts |
| `cache.py`, `rate_limit.py` | Cache and request limits, in memory or in Redis |

## `app/repositories/`: database access

`ticket_repository.py`, `reply_repository.py`, `knowledge_repository.py`, `llm_config_repository.py`, `pricing_repository.py` and `trace_repository.py` (which also holds evaluation runs). Services use them for all database work.

## `app/models/`: tables

`ticket.py`, `reply.py`, `knowledge.py`, `llm_config.py`, `pricing.py` and `trace.py`. See [Database documentation](08-database-documentation.md).

## `app/integrations/`: AI providers

| File | Purpose |
|---|---|
| `base.py` | The common interface, and the message, tool and analysis types |
| `gemini_client.py`, `openai_client.py`, `anthropic_client.py` | One client per API format |
| `factory.py` | Creates the right client from saved or `.env` settings |
| `resilience.py` | Retries and the backup provider |
| `errors.py` | Turns provider errors into clear, safe messages |

## `app/core/`: foundations

| File | Purpose |
|---|---|
| `config.py` | Reads all settings |
| `database.py` | Database connection and sessions |
| `migrations.py` | Creates and upgrades tables at startup |
| `encryption.py` | Encrypts, decrypts and masks API keys |
| `starter_prices.json` | Prices copied once into a new `model_prices` table |
| `exceptions.py` | The application's own error types |

## `frontend/`: web pages

| Page | Script in `js/pages/` | Task |
|---|---|---|
| `index.html` | `tickets.js` | All tickets |
| `new-ticket.html` | `new-ticket.js` | Create a ticket |
| `analyze.html` | `analyze.js` | Ticket analysis |
| `assist.html` | `assist.js` | Grounded replies and review |
| `documents.html` | `documents.js` | Knowledge base documents |
| `search.html` | `search.js` | Search the documents |
| `evaluation.html` | `evaluation.js` | Evaluation |
| `traces.html` | `traces.js` | Request traces |
| `chat.html` | `chat.js` | Support chat |
| `metrics.html` | `metrics.js` | Usage metrics |
| `settings.html` | `settings.js` | AI providers |

The staff dashboards and the ticket list share `js/queue.js` (the ticket table with its filters). `js/conversation.js` shows the messages on a ticket, and `js/icons.js` holds the icons.

**To add a page:** create the HTML file and its script, then add one line to `NAVIGATION` in `js/layout.js`. A test checks that every page is in the navigation.

## Other folders

| Path | Purpose |
|---|---|
| `knowledge_base/` | Six sample documents. `policy_refunds_2023_update.md` disagrees with the current refund policy **on purpose**, to test how conflicts are handled |
| `evaluation/datasets/rag_eval.json` | 15 test questions with the expected sources and answers |
| `evaluation/datasets/example_answers.json` | Hand-written answers used by the examples command |
| `evaluation/run_evaluation.py`, `examples.py` | Commands, see [Testing](12-testing.md#evaluating-answer-quality) |
| `evaluation/reports/` | Saved reports |
| `evaluation/datasets/semantic_eval.json` | 21 questions in other words than the documents, to measure search by meaning |
| `evaluation/compare_retrieval.py` | Compares the old and the new search |
| `evaluation/offline.py` | Vectors without the internet, only for tests and prepared answers |
| `scripts/seed_knowledge.py` | Loads the sample documents |
| `scripts/migrate_to_chroma.py` | Makes ChromaDB match PostgreSQL, and checks it |
| `scripts/ai_test_check.py` | Used in CI: asks Gemini to read the test output |
| `scripts/ai_review.py` | Asks Gemini to review a code change. The current CI workflow does not use it |
| `tests/` | Automated tests, see [Testing](12-testing.md) |
