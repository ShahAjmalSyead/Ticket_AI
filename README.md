# AI-Powered Customer Support Ticket System

A FastAPI backend where support agents manage customer tickets. Google Gemini analyzes each ticket and returns its category, priority, sentiment, summary, escalation flag, and a suggested reply for an agent to review.

## Tech stack
- Python, FastAPI, Pydantic
- PostgreSQL with SQLAlchemy
- Google Gemini (`google-genai`)
- Pytest

## Project structure
```
app/
  main.py            app entry point
  api/               URL routes
  models/            database tables
  schemas/           request and response shapes
  repositories/      database reads and writes
  services/          business rules
  integrations/      AI providers (Gemini lives here)
  core/              settings, database connection, exceptions
tests/               automated tests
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
4. Copy `.env.example` to `.env` and fill in your values:
   ```text
   DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/ai_support
   GEMINI_API_KEY=your-gemini-api-key
   GEMINI_MODEL=gemini-2.5-flash
   ```
   Never commit `.env`. It is listed in `.gitignore`.

## Run the server
```powershell
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/docs to try the API. Tables are created automatically on startup.

## Run the tests
```powershell
pytest -v
```
The tests use an in-memory SQLite database and a fake AI provider. They do not use your PostgreSQL database or the Gemini API.

## API endpoints

| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/tickets` | Create a ticket |
| GET | `/api/tickets` | Get all tickets |
| GET | `/api/tickets/{id}` | Get a ticket by ID |
| PATCH | `/api/tickets/{id}` | Update a ticket |
| DELETE | `/api/tickets/{id}` | Delete a ticket |
| POST | `/api/tickets/{id}/analyze` | Analyze a ticket with Gemini |

### Ticket fields
`customer_name`, `customer_email`, `subject`, `description`, and `status` (Open, In Progress, Resolved, Closed). Analysis adds `category`, `priority`, `sentiment`, `summary`, `requires_escalation`, and `suggested_response`.

### Error responses
- `404`: the ticket does not exist
- `422`: missing or invalid input
- `502`: Gemini failed, or returned an invalid response
- `500`: database error (details are hidden from the client)

## Switching AI providers
Gemini is in `app/integrations/gemini_client.py`. To add another provider, write a class that implements `AIProvider` from `app/integrations/base.py`, then change `get_ai_provider` in `app/api/tickets.py`. The ticket code does not need to change.
