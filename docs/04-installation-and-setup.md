# 4. Installation and Setup

Previous: [Technology stack](03-technology-stack.md) | [Documentation home](README.md) | Next: [Project structure](05-project-structure.md)

Commands are for **Windows PowerShell**. Where Linux or macOS differ, the command is shown separately. Run everything from the project folder.

## 4.1 Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.12 or newer | Developed and tested with 3.14 |
| PostgreSQL | Running, with a user that may create a database. Developed with version 18 |
| Git | To download the code |
| An API key from one AI provider | Gemini, OpenAI, Groq or Anthropic. Only needed for the AI features |
| Redis | Optional, see [Configuration](09-configuration.md#caching-and-rate-limits) |

Check what is installed:

```powershell
python --version
git --version
psql --version
```

## 4.2 Get the code

```powershell
git clone https://github.com/ShahAjmalSyead/Ticket_AI.git
cd Ticket_AI
```

New work is done on feature branches and may not be in `main` yet. If a file described here is missing, switch to the branch that has it, for example `git checkout feature/task-2`.

## 4.3 Install the packages

Create a virtual environment, so the packages stay separate from other projects:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux or macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 4.4 Create the database

```powershell
psql -U postgres -c "CREATE DATABASE ai_support;"
```

You do not need to create any tables. The application does that when it starts.

## 4.5 Configure the environment

1. Copy the example file:

   ```powershell
   Copy-Item .env.example .env
   ```

   Linux or macOS: `cp .env.example .env`

2. Create an encryption key:

   ```powershell
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

3. Open `.env` and fill in at least these values:

   ```ini
   DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/ai_support
   ENCRYPTION_KEY=PASTE_THE_GENERATED_KEY
   LLM_PROVIDER=gemini
   GEMINI_API_KEY=YOUR_GEMINI_API_KEY
   ```

   Uploading documents and searching by meaning always use this `GEMINI_API_KEY`. Models for answers can also be added later on the **AI providers** page.

4. If the project is in a synchronised folder such as OneDrive, set `CHROMA_PATH` to a folder outside it, for example `CHROMA_PATH=C:/ai-support-chroma`. Synchronising can damage a database that is in use.

Keep a safe copy of `ENCRYPTION_KEY`. Without it, API keys saved in the application cannot be read again. Never commit `.env`; Git already ignores it. All settings are described in [Configuration](09-configuration.md).

## 4.6 Start the application

```powershell
python -m uvicorn app.main:app --reload
```

`--reload` restarts the server when the Python code changes. Use it only for development.

This one command starts everything. The backend also serves the frontend, so **there is no separate frontend to build or start**.

| Address | What it shows |
|---|---|
| http://127.0.0.1:8000 | The web pages |
| http://127.0.0.1:8000/docs | Interactive API page |
| http://127.0.0.1:8000/redoc | API reference |

Press **Ctrl + C** to stop the server.

## 4.7 Tables and upgrades

Every start creates missing tables and upgrades older ones. It is safe to repeat and keeps existing data. No migration command exists or is needed. After you download a newer version of the code, restart the server.

**Upgrading from a version without ChromaDB:** stop the server, install the packages again, and run once:

```powershell
python scripts/migrate_to_chroma.py
```

It creates new vectors for all documents, saves them in ChromaDB, and checks that every document can be found. Documents and their IDs stay the same, and it is safe to run again. The old vectors stay in the table `knowledge_embeddings`, unused. Once you are satisfied, `--drop-old-vectors` deletes that table.

## 4.8 Load the sample documents (recommended)

```powershell
python scripts/seed_knowledge.py
```

This adds the six documents in `knowledge_base/`. Stop the server first, because only one program can use ChromaDB at a time. Running it again skips the files that are already loaded.

Expected output on a new database:

```text
loaded faq_orders_and_accounts.md
loaded policy_refunds_and_cancellations.md
loaded policy_refunds_2023_update.md
loaded product_guide_payment_methods.md
loaded resolved_tickets_login_and_app.md
loaded troubleshooting_payments.md
Done. 6 document(s) loaded.
```

## 4.9 Check that it works

1. Open http://127.0.0.1:8000 and create a ticket on the **New ticket** page.
2. Open **Search** and search for `The bank refused my Visa`. The first result should be the payments guide, although it uses other words.
3. Open **AI providers**, add a model and press **Test**.
4. Open **Grounded replies**, choose the ticket and press **Draft grounded reply**.

For the **Agent workflow** page, also set up and start the [MCP tool server](16-agent-workflow.md#7-starting-stopping-and-connecting).

To run the automated tests, use `pytest`. They need no database and no API key. See [Testing](12-testing.md).

If something fails, see [Troubleshooting](14-troubleshooting.md).
