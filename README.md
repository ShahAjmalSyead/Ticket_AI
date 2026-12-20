# AI-Powered Customer Support Ticket System

A FastAPI backend where support agents manage customer tickets. An AI provider (Gemini or OpenAI) analyzes each ticket and returns its category, priority, sentiment, summary, escalation flag, and a suggested reply for an agent to review. The AI never sends replies to customers.

## Tech stack
- Python, FastAPI, Pydantic
- PostgreSQL with SQLAlchemy
- AI providers: Google Gemini (`google-genai`) and OpenAI (REST via `httpx`)
- `cryptography` (Fernet) to encrypt saved API keys
- Pytest

## Project structure
```
app/
  main.py            app entry point
  api/               URL routes (tickets, llm_config)
  models/            database tables
  schemas/           request and response shapes
  repositories/      database reads and writes
  services/          business rules (ticket, analysis, llm_service, llm_config_service, support_tools)
  integrations/      AI providers (gemini_client, openai_client), base interface, factory
  core/              settings, database connection, encryption, exceptions
tests/               automated tests (no live AI calls)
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

## Configuration

| Setting | Purpose |
|---------|---------|
| `DATABASE_URL` | PostgreSQL connection |
| `LLM_PROVIDER` | `gemini` or `openai`. Used when no saved configuration is active |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini settings |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | OpenAI settings |
| `ENCRYPTION_KEY` | Encrypts API keys saved through the `/api/llm` endpoints |

Model names change over time. Check the provider's documentation before you rely on a default.

## Run the server
```powershell
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/docs to try the API. Tables are created automatically on startup.

## Run the tests
```powershell
pytest -v
```
The tests use an in-memory SQLite database and fake AI providers. They do not use your PostgreSQL database, and they make no paid API calls.

## API endpoints

### Tickets

| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/tickets` | Create a ticket |
| GET | `/api/tickets` | Get all tickets |
| GET | `/api/tickets/{id}` | Get a ticket by ID |
| PATCH | `/api/tickets/{id}` | Update a ticket |
| DELETE | `/api/tickets/{id}` | Delete a ticket |
| POST | `/api/tickets/{id}/analyze` | Analyze a ticket with the active AI provider |

### Saved AI configurations

| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/llm/configurations` | Save a provider, model and API key |
| GET | `/api/llm/configurations` | List saved configurations (keys masked) |
| GET | `/api/llm/configurations/{id}` | Show one configuration |
| PUT | `/api/llm/configurations/{id}` | Change a configuration (send `api_key` only to replace it) |
| DELETE | `/api/llm/configurations/{id}` | Delete a configuration (not allowed while it is active) |
| POST | `/api/llm/configurations/{id}/activate` | Make this configuration the active one |
| GET | `/api/llm/active` | Show the active configuration |

Only one configuration is active at a time. When none is active, the `.env` settings are used.

### Ticket fields
`customer_name`, `customer_email`, `subject`, `description`, and `status` (Open, In Progress, Resolved, Closed). Analysis adds `category`, `priority`, `sentiment`, `summary`, `requires_escalation`, and `suggested_response`.

### Error responses
- `404`: the ticket or configuration does not exist
- `409`: duplicate configuration name, or trying to delete the active configuration
- `422`: missing or invalid input
- `502`: the AI provider failed, returned an invalid response, or is not configured
- `500`: database or encryption-setup error (details are hidden from the client)

## AI provider design

- `app/integrations/base.py` defines the common interface (`AIProvider.chat`) and the shared message types.
- `gemini_client.py` and `openai_client.py` only translate messages and call their service.
- `app/services/llm_service.py` builds the prompt, runs the tool-calling loop (at most 3 tool rounds), and checks the final answer against the `TicketAnalysis` model. Malformed or incomplete output is rejected with a `502`.
- `app/integrations/factory.py` builds a provider from a name, key and model.
- The tool `lookup_ticket` lets the AI read another ticket by number. It never returns the customer's name or email.

### Adding another provider (Anthropic)

Anthropic is a documented extension, not yet implemented. To add it:
1. Create `app/integrations/anthropic_client.py` with a class that subclasses `AIProvider`, sets `name = "anthropic"`, and implements `chat`.
2. Add a branch for `"anthropic"` in `create_provider` and `build_provider` in `app/integrations/factory.py`.
3. Add `"anthropic"` to `ProviderName` in `app/schemas/llm_config.py`.
4. Add tests with a fake HTTP transport, the same way `tests/test_openai_client.py` does.

The ticket code does not need to change.

## Library choices

- **Pydantic** validates every structured AI answer. We did not use a separate output parser.
- **httpx** calls OpenAI directly. This avoids another SDK, since `httpx` was already a dependency.
- **cryptography (Fernet)** encrypts saved API keys.
- **Planned:** PostgreSQL with pgvector for vector search, Gemini embeddings, and our own metrics code for evaluation.
- **Not used:** LangChain and Langfuse. The application's own code is small enough to be clearer than an extra framework, and tracing is stored in our database. Redis is planned only if Docker is available.
