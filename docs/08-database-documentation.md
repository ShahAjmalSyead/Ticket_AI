# 8. Database Documentation

Previous: [API documentation](07-api-documentation.md) | [Documentation home](README.md) | Next: [Configuration](09-configuration.md)

## Technology

- **PostgreSQL**, reached through SQLAlchemy and the `psycopg` driver. The address is `DATABASE_URL`.
- Tables are defined in `app/models/` and created at startup by `app/core/migrations.py`.
- The automated tests use SQLite in memory instead.

## ER diagram

```mermaid
erDiagram
    tickets ||--o{ reply_drafts : "has"
    tickets ||--o{ ticket_messages : "has"
    tickets ||--o{ ticket_events : "has"
    users |o--o{ tickets : "is assigned"
    knowledge_documents ||--o{ knowledge_chunks : "is split into"
    llm_providers ||--o{ llm_provider_configs : "offers"

    tickets {
        int id PK
        varchar customer_name
        varchar customer_email
        varchar subject
        text description
        enum status
        varchar category
        varchar priority
        timestamptz escalated_at
    }
    reply_drafts {
        int id PK
        int ticket_id FK
        varchar status
        json draft
        text final_response
        varchar reviewed_by
    }
    knowledge_documents {
        int id PK
        varchar title
        varchar filename
        varchar document_type
        varchar category
        int chunk_count
        varchar content_hash
    }
    knowledge_chunks {
        int id PK
        int document_id FK
        int chunk_index
        text content
    }
    llm_providers {
        int id PK
        varchar slug UK
        varchar name UK
        varchar api_format
        text encrypted_api_key
    }
    llm_provider_configs {
        int id PK
        varchar name UK
        varchar provider FK
        varchar model
        boolean is_active
        boolean is_fallback
    }
    model_prices {
        int id PK
        varchar provider
        varchar model
        float input_per_million
        float output_per_million
    }
    llm_traces {
        int id PK
        varchar operation
        int ticket_id
        varchar status
        float estimated_cost
        json spans
    }
    evaluation_runs {
        int id PK
        varchar dataset
        json summary
        json results
    }
```

The diagram shows the main columns. All columns are listed below.

`llm_traces.ticket_id` is a plain number without a foreign key, so a trace outlives its ticket. `model_prices` is not linked either: traces keep their own copy of the price. `evaluation_runs` is not linked to other tables; its results hold trace IDs inside JSON.

## Relationships

| From | To | Type | When the parent is deleted |
|---|---|---|---|
| `reply_drafts.ticket_id` | `tickets.id` | Many to one | Drafts are deleted |
| `ticket_messages.ticket_id`, `ticket_events.ticket_id`, `ticket_notes.ticket_id` | `tickets.id` | Many to one | They are deleted |
| `tickets.assigned_to_id` | `users.id` | Many to one | The ticket becomes unassigned |
| `knowledge_chunks.document_id` | `knowledge_documents.id` | Many to one | Passages are deleted |
| `llm_provider_configs.provider` | `llm_providers.slug` | Many to one | Refused while models exist |

## Tables

"Optional" means the column may be empty (`NULL`). All `id` columns are integers that count up. Times are stored with a time zone.

### `users`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `email` | VARCHAR(255) | No | Unique |
| `full_name` | VARCHAR(100) | No | |
| `password_hash` | VARCHAR(300) | No | PBKDF2-SHA256 with a random salt |
| `role` | ENUM `role` | No | `CUSTOMER` (shown as User), `SUPPORT_AGENT` or `ADMIN` |
| `is_active` | BOOLEAN | No | A deactivated account cannot sign in |
| `is_service` | BOOLEAN | No | True for the account of the MCP tool server |
| `created_at` | TIMESTAMPTZ | No | |

### `ticket_messages`

The conversation both sides see: `id`, `ticket_id`, `from_staff`, `author_id`, `author_name`, `body`, `created_at`.

### `ticket_events`

The history of a ticket: `id`, `ticket_id`, `kind` (`created`, `status`, `assigned`, `unassigned`, `accepted`), `detail`, `actor_id`, `actor_name`, `created_at`.

### `tickets`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `customer_name` | VARCHAR(100) | No | |
| `customer_email` | VARCHAR(255) | No | |
| `subject` | VARCHAR(200) | No | |
| `description` | TEXT | No | |
| `status` | ENUM `ticketstatus` | No | Stored as `OPEN`, `IN_PROGRESS`, `UNDER_REVIEW`, `NEEDS_INFORMATION`, `RESOLVED`, `CLOSED`. The API shows `Open`, `In Progress`, `Under Review`, `Needs Information`, `Resolved`, `Closed`. On PostgreSQL the two new values are added to the type at startup |
| `category` | VARCHAR(20) | Yes | From the AI analysis |
| `priority` | VARCHAR(20) | Yes | From the AI analysis |
| `sentiment` | VARCHAR(20) | Yes | From the AI analysis |
| `summary` | TEXT | Yes | From the AI analysis |
| `requires_escalation` | BOOLEAN | Yes | From the AI analysis |
| `suggested_response` | TEXT | Yes | First draft from the analysis, not checked |
| `escalated_at` | TIMESTAMPTZ | Yes | Set while the ticket waits for a person |
| `escalation_reason` | VARCHAR(500) | Yes | |
| `owner_id` | INTEGER | Yes | The customer account that opened the ticket. Empty if staff recorded it |
| `assigned_to_id` | INTEGER | Yes | The support agent working on it |
| `assigned_at`, `accepted_at` | TIMESTAMPTZ | Yes | When it was assigned, and when that agent accepted it |
| `resolved_at` | TIMESTAMPTZ | Yes | When it was resolved or closed. Emptied if it is reopened. Tickets finished before this column existed have none |
| `created_at`, `updated_at` | TIMESTAMPTZ | No | |

### `reply_drafts`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `ticket_id` | INTEGER | No | Foreign key to `tickets`, indexed |
| `status` | VARCHAR(20) | No | `pending`, `approved`, `rejected` or `superseded` |
| `draft` | JSON | No | The complete AI result. A review never changes it |
| `final_response` | TEXT | Yes | The approved text |
| `reviewed_by` | VARCHAR(100) | Yes | Name typed by the agent |
| `review_note` | TEXT | Yes | Note from a rejection |
| `created_at` | TIMESTAMPTZ | No | |
| `reviewed_at` | TIMESTAMPTZ | Yes | |
| `sent_at` | TIMESTAMPTZ | Yes | When the approved text was sent to the customer. Empty if it was only approved |

### `knowledge_documents`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `title` | VARCHAR(200) | No | |
| `filename` | VARCHAR(255) | No | The original file is not stored, only its name and text |
| `document_type` | VARCHAR(30) | No | |
| `category` | VARCHAR(20) | No | |
| `chunk_count` | INTEGER | No | Number of passages |
| `content_hash` | VARCHAR(64) | Yes | Fingerprint of the text, indexed. Finds a second upload of the same text |
| `created_at` | TIMESTAMPTZ | No | |
| `updated_at` | TIMESTAMPTZ | Yes | Last update |

### `knowledge_chunks`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `document_id` | INTEGER | No | Foreign key to `knowledge_documents`, indexed |
| `chunk_index` | INTEGER | No | Position in the document, from 0 |
| `content` | TEXT | No | The passage |

### ChromaDB: the vectors

The vectors are not in PostgreSQL. ChromaDB keeps them in the folder `CHROMA_PATH`, in one collection for each embedding model and size, for example `knowledge-gemini-embedding-2-768`. So vectors of different models are never mixed. The collection also stores the name of the model and the number of dimensions. It compares by cosine similarity.

| Part of an entry | Content |
|---|---|
| ID | `chunk-` and the ID from `knowledge_chunks`. Saving a passage again replaces its entry |
| Vector | 768 numbers from Gemini |
| Document | The text of the passage |
| Metadata | `chunk_id`, `document_id`, `chunk_index`, `title`, `filename`, `document_type`, `category`, `content_hash` |

PostgreSQL is the source of truth. `python scripts/migrate_to_chroma.py` makes ChromaDB match it again, at any time.

Databases from an older version also have the table `knowledge_embeddings` with the earlier vectors. It is no longer used. See [Tables and upgrades](04-installation-and-setup.md#47-tables-and-upgrades).

### `llm_providers`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `slug` | VARCHAR(30) | No | Unique short name, for example `gemini`. Never changes |
| `name` | VARCHAR(100) | No | Unique display name |
| `api_format` | VARCHAR(20) | No | `openai`, `gemini` or `anthropic` |
| `base_url` | VARCHAR(300) | Yes | Empty means the official address |
| `encrypted_api_key` | TEXT | Yes | Key shared by the provider's models, encrypted |
| `is_builtin` | BOOLEAN | No | |
| `created_at`, `updated_at` | TIMESTAMPTZ | No | |

The four built-in providers are added when the table is created.

### `llm_provider_configs`

One row per saved model.

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `name` | VARCHAR(100) | No | Unique |
| `provider` | VARCHAR(30) | No | Foreign key to `llm_providers.slug` |
| `model` | VARCHAR(100) | No | Model ID as the provider writes it |
| `base_url` | VARCHAR(300) | Yes | Own address of this model |
| `encrypted_api_key` | TEXT | Yes | Own key of this model, encrypted |
| `is_active` | BOOLEAN | No | The model in use. The application keeps this to one row |
| `is_fallback` | BOOLEAN | No | The backup. The application keeps this to one row |
| `created_at`, `updated_at` | TIMESTAMPTZ | No | |

### `model_prices`

The current price of each model. The pair of `provider` and `model` is unique.

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `provider` | VARCHAR(30) | No | The provider's `slug` |
| `model` | VARCHAR(100) | No | The exact model ID |
| `input_per_million` | FLOAT | No | Price of 1 million input tokens |
| `output_per_million` | FLOAT | No | Price of 1 million output tokens |
| `currency` | VARCHAR(3) | No | Always `USD` |
| `updated_at` | TIMESTAMPTZ | No | When the price was last entered |

### `llm_traces`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `operation` | VARCHAR(50) | No | `analyze`, `assist`, `evaluation` or `connection_test`, indexed |
| `ticket_id` | INTEGER | Yes | No foreign key |
| `status` | VARCHAR(30) | No | `ok`, `answered`, `needs_review`, `insufficient_evidence`, `invalid_output` or `error` |
| `provider`, `model` | VARCHAR(30), VARCHAR(100) | Yes | What answered, or failed last |
| `prompt_version` | VARCHAR(50) | Yes | For example `grounded_support@v1` |
| `latency_ms` | FLOAT | No | Total time |
| `input_tokens`, `output_tokens` | INTEGER | Yes | Reported by the provider, or estimated |
| `usage_estimated` | BOOLEAN | Yes | True when tokens were estimated |
| `input_cost`, `output_cost` | FLOAT | Yes | In USD, at the price of that moment. Empty without a price |
| `estimated_cost` | FLOAT | Yes | Input and output cost together |
| `error_type` | VARCHAR(100) | Yes | |
| `error_message` | TEXT | Yes | Only messages written by this application |
| `scores` | JSON | Yes | Quality scores |
| `spans` | JSON | No | The steps, in order. Each AI call holds its model, tokens, prices and costs |
| `created_at` | TIMESTAMPTZ | No | |

### `evaluation_runs`

| Column | Type | Optional | Description |
|---|---|---|---|
| `id` | INTEGER | No | Primary key |
| `dataset` | VARCHAR(200) | No | Name of the question set |
| `case_count` | INTEGER | No | |
| `summary` | JSON | No | Average scores and labels |
| `results` | JSON | No | One entry per question |
| `created_at` | TIMESTAMPTZ | No | |

## Data flow

```mermaid
flowchart LR
    U["Upload"] --> KD[("knowledge_documents<br/>knowledge_chunks<br/>and ChromaDB")]
    T["New ticket"] --> TK[("tickets")]
    TK --> AN["Analysis"] --> TK
    KD --> AN
    TK --> GR["Grounded reply"]
    KD --> GR
    GR --> RD[("reply_drafts")]
    GR -->|"escalation"| TK
    CF[("llm_providers<br/>llm_provider_configs")] -->|"model and key"| AN
    CF --> GR
    MP[("model_prices")] -->|"price"| TR
    AN --> TR[("llm_traces")]
    GR --> TR
    EV["Evaluation"] --> ER[("evaluation_runs")]
    EV --> TR
```

## Upgrading older databases

`init_database` runs at every start:

1. It creates missing tables.
2. It adds columns that older versions lack: `base_url` and `is_fallback` on saved models, `error_message`, `scores`, `usage_estimated`, `input_cost` and `output_cost` on traces, and the two escalation columns on tickets.
3. It adds built-in providers that are missing. A provider that a user added at Groq's address becomes the built-in Groq, with its key and models.

When `model_prices` is created, the prices from `app/core/starter_prices.json` are copied into it. This happens once, so later changes are not overwritten.

Existing rows are kept. There is no version table and no way to go back automatically, so [make a backup](13-deployment.md#database) before an upgrade.

Nothing is deleted automatically. Traces, superseded drafts and evaluation runs stay until someone removes them in the database.
