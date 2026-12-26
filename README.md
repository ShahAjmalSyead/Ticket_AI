# AI-Powered Customer Support Copilot

A web application that helps support teams answer customer tickets. AI sorts each ticket and drafts a reply from the company's own documents, with sources. **The AI never sends anything to a customer:** a support agent reviews and approves every reply.

Built with Python, FastAPI, PostgreSQL and plain HTML, CSS and JavaScript. Works with Google Gemini, OpenAI, Groq, Anthropic Claude and other OpenAI-compatible services.

![Grounded reply with its source and the review form](docs/images/grounded-reply.png)

*Example with sample data and a simulated AI service.*

## Features

- **Three roles:** separate logins and dashboards for customers, support agents and administrators
- **Tickets:** create, assign, answer, close and escalate customer tickets
- **AI analysis:** category, priority, sentiment and summary
- **Grounded replies:** drafts based only on company documents, with citations and automatic checks
- **Agent review:** edit and approve, or reject, every draft
- **Knowledge base:** upload PDF, TXT and Markdown files, and search them
- **AI providers:** save models with encrypted keys, test them, switch between them, and set a backup
- **Quality and cost:** evaluation, step-by-step traces, usage metrics, and the cost of every AI call
- **Reliability:** timeouts, retries, backup model, caching and rate limits

## Quick start

You need Python 3.12 or newer, PostgreSQL, and an API key from an AI provider. In Windows PowerShell:

```powershell
git clone https://github.com/ShahAjmalSyead/Ticket_AI.git
cd Ticket_AI
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
psql -U postgres -c "CREATE DATABASE ai_support;"
Copy-Item .env.example .env
```

Open `.env` and set `DATABASE_URL`, `ENCRYPTION_KEY` and your AI key. Create the encryption key with:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Start the application. This also creates the tables:

```powershell
python -m uvicorn app.main:app --reload
```

In a second window, with `.venv` activated, load the sample documents:

```powershell
python scripts/seed_knowledge.py
```

Create the first administrator. The password is typed in hidden:

```powershell
python scripts/create_staff.py --role admin --email you@company.com --name "Your Name"
```

Open http://127.0.0.1:8000 for the application, or http://127.0.0.1:8000/docs for the interactive API page. The [installation guide](docs/04-installation-and-setup.md) explains each step, and covers Linux and macOS.

> **Security:** users sign in, and the server checks their role on every request. It does not provide HTTPS itself, so add it before use on a network. See [Security](docs/11-security.md).

## Documentation

| Document | Content |
|---|---|
| [Documentation home](docs/README.md) | Index, terms and where to start |
| [Project overview](docs/01-project-overview.md) | Purpose, features, users |
| [System architecture](docs/02-system-architecture.md) | Parts, how they communicate, design choices |
| [Technology stack](docs/03-technology-stack.md) | Technologies and versions |
| [Installation and setup](docs/04-installation-and-setup.md) | Step-by-step installation |
| [Project structure](docs/05-project-structure.md) | Folders and files |
| [Functional documentation](docs/06-functional-documentation.md) | How each feature works |
| [API documentation](docs/07-api-documentation.md) | Every endpoint with examples |
| [Database documentation](docs/08-database-documentation.md) | Tables and relationships |
| [Configuration](docs/09-configuration.md) | All environment variables |
| [User guide](docs/10-user-guide.md) | How to use each page |
| [Security](docs/11-security.md) | What is protected, and what is not |
| [Testing](docs/12-testing.md) | Tests, evaluation, and [how the quality scores work](docs/12-testing.md#scores) |
| [Deployment](docs/13-deployment.md) | Running it on a server |
| [Troubleshooting](docs/14-troubleshooting.md) | Common problems and FAQ |
| [Future improvements](docs/15-future-improvements.md) | Known limitations and ideas |

## Tests

```powershell
pytest
```

The tests need no database and no API key, and make no paid AI calls.
