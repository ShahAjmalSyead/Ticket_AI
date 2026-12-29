# 2. System Architecture

Previous: [Project overview](01-project-overview.md) | [Documentation home](README.md) | Next: [Technology stack](03-technology-stack.md)

## Overall architecture

The application is one Python program. The same server answers the API and serves the web pages, so there is no separate frontend server. Only the [MCP tool server](16-agent-workflow.md), which makes the changes of the agent workflow, runs as a second program.

```mermaid
flowchart LR
    Agent["Customer, support agent<br/>or admin (web browser)"]
    subgraph Server["FastAPI server"]
        Pages["Web pages<br/>frontend/"]
        API["API routes<br/>app/api"]
        Services["Services<br/>app/services"]
        Repos["Repositories<br/>app/repositories"]
        Clients["AI provider clients<br/>app/integrations"]
        Flow["Agent workflow and MCP client<br/>app/agents, app/workflows, app/mcp_client"]
    end
    DB[("PostgreSQL")]
    Chroma[("ChromaDB<br/>vectors, in a folder")]
    Embed["Gemini embedding model"]
    Redis[("Redis<br/>optional")]
    AI["AI provider<br/>Gemini, OpenAI, Groq,<br/>Anthropic or compatible"]

    Agent -->|"opens pages"| Pages
    Agent -->|"JSON over HTTP"| API
    API --> Services
    Services --> Repos --> DB
    Repos --> Chroma
    Services -->|"passages and questions"| Embed
    Services --> Clients -->|"HTTPS"| AI
    Services --> Flow --> Clients
    Flow -->|"approved changes"| MCP["MCP tool server<br/>mcp_server"]
    MCP -->|"JSON over HTTP"| API
    Services -.->|"search cache,<br/>rate limits"| Redis
```

## Backend architecture

The backend has layers. Each layer only uses the ones below it.

| Layer | Folder | Responsibility |
|---|---|---|
| Routes | `app/api` | Read the request, call a service, turn errors into HTTP status codes |
| Schemas | `app/schemas` | Describe and check request and response data |
| Services | `app/services` | Business rules, AI prompts, search, checks, evaluation |
| Repositories | `app/repositories` | All database reads and writes |
| Models | `app/models` | Database tables |
| Agents | `app/agents` | The supervisor's rules, the research, analysis and execution agents, and their prompts |
| Workflows | `app/workflows` | The graph that connects the agents, their shared state and the checkpoints |
| MCP client | `app/mcp_client` | Calls the MCP tool server |
| Integrations | `app/integrations` | Talk to AI providers, with retries and a backup |
| Core | `app/core` | Settings, database and ChromaDB connection, table upgrades, encryption, error types |

FastAPI's dependency system connects the layers. Each request gets its own database session, which is closed afterwards. Tests use the same system to replace the AI provider with a fake one.

At startup, `init_database` in `app/core/migrations.py` creates missing tables and upgrades older ones. The application then opens ChromaDB and logs a warning if passages have no vector. When it stops, it closes ChromaDB.

## Frontend architecture

The frontend is plain HTML, CSS and JavaScript modules. There is no framework and no build step.

- Each task has its own page (`frontend/*.html`) and its own script (`frontend/js/pages/*.js`).
- `frontend/js/layout.js` draws the sidebar and the top bar (search, notifications, role) on every page.
- `frontend/js/common.js` holds shared helpers: API calls, reading streams, safe display of text, messages and the ticket picker.
- Pages use the public API only. Everything a page does can also be done through the [API](07-api-documentation.md).

## Database architecture

There are two databases, each with its own job:

| Database | Stores |
|---|---|
| PostgreSQL | All application data: users, tickets, reply drafts, documents and the text of their passages, AI provider settings, model prices, traces and evaluation runs |
| ChromaDB | One vector for each passage, with its text and details, for search by meaning |

ChromaDB runs inside the application and saves to the folder `CHROMA_PATH`. It can always be rebuilt from PostgreSQL. Both are described in [Database documentation](08-database-documentation.md).

## The RAG pipeline

RAG means that the AI answers from your own documents, which are searched first.

```mermaid
flowchart TB
    subgraph Upload
        F["PDF, TXT or Markdown"] --> X["Read the text"] --> C["Split into passages"]
        C --> E1["Gemini: a vector for each passage"]
        C --> P[("PostgreSQL<br/>document and passages")]
        E1 --> V[("ChromaDB<br/>vectors and details")]
    end
    subgraph Question
        Q["Question"] --> E2["Gemini: a vector for the question"] --> S["ChromaDB: closest in meaning"]
        Q --> K["BM25: shared words"]
        S --> M["Add both strengths, remove repeats"]
        K --> M
        M --> G["Keep passages that are related"] --> L["The AI answers from them"]
    end
    V -.-> S
    P -.-> K
```

The chatbot, the ticket analysis, the grounded replies, the agent workflow and the Search page all use this same search. The steps are explained in [6.6](06-functional-documentation.md#how-search-works).

## How the parts communicate

| From | To | How |
|---|---|---|
| Browser | Server | HTTP with JSON. File uploads use `multipart/form-data` |
| Server | Browser, while a reply is drafted | Server-sent events (`/assist/stream`) |
| Server | PostgreSQL | SQLAlchemy with the `psycopg` driver |
| Server | AI provider | HTTPS, through the provider's SDK or REST API |
| Server | MCP tool server | MCP over HTTP, with a shared token |
| MCP tool server | Server | HTTP with JSON, signed in with its own service account |
| Server | Redis, if set | The `redis` client, with a 1 second timeout |

### Ticket analysis

```mermaid
sequenceDiagram
    actor Agent
    participant API as API route
    participant AS as Analysis service
    participant AI as AI provider
    participant KB as Knowledge base
    participant DB as Database

    Agent->>API: POST /api/tickets/1/analyze
    API->>AS: analyze_ticket(1)
    AS->>DB: read the ticket
    AS->>AI: prompt with subject and description
    loop up to 3 tool rounds
        AI-->>AS: asks for search_knowledge or lookup_ticket
        AS->>KB: run the tool
        AS->>AI: tool result
    end
    AI-->>AS: JSON answer
    AS->>AS: check the JSON
    AS->>DB: save the analysis and the trace
    AS-->>API: updated ticket
    API-->>Agent: 200 with the ticket
```

If the AI call fails, the ticket keeps its previous analysis and the API returns `502`.

### Grounded reply

```mermaid
flowchart TD
    A["Ticket subject and description"] --> B["Rewrite the query<br/>and search the documents"]
    B --> C["Ask the AI for a reply<br/>using numbered sources"]
    C --> D{"Valid JSON?"}
    D -->|"no, first time"| C
    D -->|"no, second time"| R["needs_review"]
    D -->|yes| E{"Do the documents<br/>answer the ticket?"}
    E -->|no| N["insufficient_evidence"]
    E -->|yes| F{"All checks passed?"}
    F -->|no| R
    F -->|yes| K["answered"]
    R --> S["Escalate the ticket"]
    N --> S
    K --> P["Save as a pending draft"]
    S --> P
    P --> V["Agent approves or rejects"]
```

A verified (`answered`) reply also escalates the ticket if the AI asks for a person or rates it Critical. The checks are listed in [6.3](06-functional-documentation.md#63-grounded-replies).

## External services

| Service | Needed? | Used for | Connected through |
|---|---|---|---|
| Gemini embedding model | Needed for uploads and search by meaning | Vectors of passages and questions | `google-genai` SDK |
| Google Gemini | One AI provider is needed for the AI features | Analysis and replies | `google-genai` SDK |
| OpenAI | Alternative | The same | REST API through `httpx` |
| Groq | Alternative | The same | OpenAI-format REST API at `https://api.groq.com/openai/v1` |
| Anthropic Claude | Alternative | The same | `anthropic` SDK |
| Other OpenAI-compatible services | Optional, added through the API | The same | REST API through `httpx` |
| Redis | Optional | Sharing the search cache and rate limits between server processes | `redis` client |
| GitHub Actions | Development only | Runs the tests on each push, then asks Gemini to read the result | `.github/workflows/ci.yml` |

Ticket management works without any AI provider. Uploading documents needs Gemini. Without Gemini, search still works, but only by shared words.

**Data sent to Gemini for search:** the text and title of every uploaded document, and every search question. This is so with any AI provider. On Google's free tier, Google may use this text to improve its products, so use a paid key for private documents.

**Data sent to the AI provider:** the ticket's subject and description, passages from company documents and, when the AI uses the `lookup_ticket` tool, another ticket's subject, status, category, priority and summary. The customer's name and email fields are not sent. Personal details typed into the subject or description are sent.

## Design choices

| Choice | Reason | Trade-off |
|---|---|---|
| Gemini embeddings | Finds passages by meaning, also when no word is the same | Needs a key and the internet, takes about half a second, and sends the text to Google |
| ChromaDB inside the application | A real vector database with nothing extra to install or run | Only one process can use it at a time, so one server process |
| Meaning and words together | Meaning finds reworded questions, words find exact codes and names. Search survives a Gemini outage | BM25 still reads every passage from PostgreSQL. Meant for a small knowledge base |
| Strengths are added, not places in the lists | With places, one ordinary shared word could beat the right passage | The scale belongs to the embedding model, so `EMBEDDING_MIN_SIMILARITY` must be measured again for another model |
| Plain Python for analysis and replies, LangGraph only for the agent workflow | Simple steps stay easy to follow. The workflow needs saved progress and a pause for approval, which LangGraph offers | Two styles in one project |
| Traces in the project's own database | Data stays in-house, no extra account | No ready-made monitoring tool |
| Word-overlap quality scores | Free and repeatable | A correct paraphrase can score low |
| Reply streamed only after the checks pass | Unverified text is never shown as an answer | The agent waits until the AI has finished writing |
| Upgrade steps in code instead of Alembic | Simple to run: they happen at startup | No version history and no way to roll back |
