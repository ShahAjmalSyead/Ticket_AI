# AI-Powered Customer Support Copilot

A web application that helps support teams answer customer tickets. AI sorts each ticket and drafts a reply from the company's own documents, with sources. **The AI never sends anything to a customer:** a support agent reviews and approves every reply.

Built with Python, FastAPI, PostgreSQL and plain HTML, CSS and JavaScript. Works with Google Gemini, OpenAI, Groq, Anthropic Claude and other OpenAI-compatible services.

![Grounded reply with its source and the review form](docs/images/grounded-reply.png)

*Example with sample data and a simulated AI service.*

## Features

- **Roles:** separate logins and dashboards for customers, support agents and admins
- **Tickets:** create, assign, answer, close and escalate customer tickets
- **AI analysis:** category, priority, sentiment and summary
- **Grounded replies:** drafts based only on company documents, with citations and automatic checks
- **Agent review:** edit and approve, or reject, every draft
- **Knowledge base:** upload PDF, TXT and Markdown files, and search them
- **AI providers:** save models with encrypted keys, test them, switch between them, and set a backup
- **Support chatbot:** answers from tickets and documents within each person's permissions, and changes nothing without confirmation
- **Agent workflow:** AI agents research and propose, a person approves, and an MCP tool server makes the change
- **Quality and cost:** evaluation, step-by-step traces, usage metrics, and the cost of every AI call
- **Reliability:** timeouts, retries, backup model, caching and rate limits

## Two views

| View | For | Pages | Never shows |
|---|---|---|---|
| **Customer View** | Customers | New ticket, My tickets, Support chat | Internal notes, private sources, agent logs, tool controls |
| **Admin / Support Agent View** | Support agents and admins | Dashboards, tickets, agent workflow, grounded replies, documents, traces, and for admins also accounts and AI providers | Passwords and saved API keys |

Each view has its own sign-in option. The server checks the role on every request, not only the page.

**Customer View:** the status and the conversation, but nothing internal.

![Customer view with a ticket, its status and the reply from support](docs/images/customer-view.png)

**Admin View:** all tickets, accounts and AI numbers.

![Admin dashboard](docs/images/admin-view.png)

**Support Agent View:** the plan of the AI agents waits for a decision.

![Agent workflow page with a proposed plan, the approval buttons, sources and log](docs/images/agent-workflow.png)

*All screenshots use made-up people and a simulated AI service.*

## Architecture

```mermaid
flowchart LR
    C["Customer View"] --> API
    S["Admin / Support Agent View"] --> API
    subgraph App["FastAPI application, port 8000"]
        API["API and permissions"] --> T["Tickets, documents, replies"]
        API --> W
        subgraph W["LangGraph workflow"]
            SUP["Supervisor"] <--> RES["Research"]
            SUP <--> ANA["Analysis"]
            SUP <--> EXE["Execution<br/>pauses for approval"]
        end
        W --> CL["MCP client"]
    end
    T --> DB[("PostgreSQL<br/>data and checkpoints")]
    W --> DB
    ANA --> AI["AI provider"]
    CL -->|"shared token"| MCP["MCP tool server<br/>mcp_server, port 8765"]
    MCP -->|"service account"| API
```

The agents share one typed state (`app/workflows/state.py`). The supervisor chooses the next agent (`app/agents/supervisor.py`), and
progress is saved after every step, so a paused run survives a restart. The MCP server has no database access: it calls the API like any
other user, and refuses a change that nobody approved. More in [Agent workflow and MCP](docs/16-agent-workflow.md) and
[System architecture](docs/02-system-architecture.md).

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

Then load the sample documents. Stop the application first (Ctrl + C) and start it again afterwards, because only one program can use the vector database at a time:

```powershell
python scripts/seed_knowledge.py
```

Open http://127.0.0.1:8000 for the application, or http://127.0.0.1:8000/docs for the interactive API page. The first time, the sign-in page asks you to create the first admin. The [installation guide](docs/04-installation-and-setup.md) explains each step, and covers Linux and macOS.

> **Security:** users sign in, and the server checks their role on every request. It does not provide HTTPS itself, so add it before use on a network. See [Security](docs/11-security.md).

## How to run each part

Run every command in the project folder, with `.venv` activated.

| Part | How to run it | Address |
|---|---|---|
| Database | PostgreSQL runs as a service on your computer. The tables are created when the backend starts | Port 5432 |
| Vector database | ChromaDB is part of the backend and saves to the folder `CHROMA_PATH`. Nothing to start | - |
| Backend | `python -m uvicorn app.main:app --reload` | http://127.0.0.1:8000 |
| Frontend | Nothing extra: the backend serves the pages, and there is no build step | The same |
| Agent workflow | Part of the backend. Start a run on the **Agent workflow** page, or as in the [API example](#api-example) | The same |
| MCP server | `python -m mcp_server`, see [below](#start-the-mcp-tool-server) | http://127.0.0.1:8765/mcp |
| Tests | `pytest` | - |

## Environment settings

Copy `.env.example` to `.env`. Never commit `.env`. All settings are in [Configuration](docs/09-configuration.md).

| Variable | Needed for | Meaning |
|---|---|---|
| `DATABASE_URL` | Everything | PostgreSQL connection |
| `ENCRYPTION_KEY` | Saving AI keys in the app | Encrypts saved keys |
| `GEMINI_API_KEY` | Uploading documents and searching by meaning | Always needed for these, also when another provider writes the answers |
| `CHROMA_PATH` | Search | Folder of the vector database. Choose one outside OneDrive or Dropbox |
| `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` | Only if you use that provider | You can also add a provider on the **AI providers** page |
| `SECRET_KEY` | Staying signed in after a restart | Signs the sign-in tokens |
| `MCP_SERVER_TOKEN` | Agent workflow | Secret shared by the app and the tool server |
| `MCP_SERVICE_EMAIL`, `MCP_SERVICE_PASSWORD` | Agent workflow | The account the tool server signs in with |

## Start the MCP tool server

The workflow needs it to make approved changes. Everything else works without it.

1. Create a token and put it in `.env` as `MCP_SERVER_TOKEN`:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. Create the tool server's own account, then put its email and password in `.env`:

   ```powershell
   python scripts/create_staff.py --role support_agent --service --email mcp-service@example.com --name "MCP Tool Service"
   ```

3. Restart the application, so that it reads the token. Then start the tool server in another window:

   ```powershell
   python -m mcp_server
   ```

The **MCP client** is part of the application (`app/mcp_client/client.py`), so there is nothing else to start. To check the
connection, call `GET /api/mcp/health` as in the example below. Stop the server with `Ctrl+C`.

## Tool catalogue

| Tool | Kind | Needs approval | What it does |
|---|---|---|---|
| `get_ticket` | Read | No | Reads one ticket |
| `list_tickets` | Read | No | Lists tickets, or only the escalated ones |
| `search_knowledge_base` | Read | No | Finds passages in the company documents |
| `get_ticket_history` | Read | No | Shows the workflow runs and internal notes of a ticket |
| `update_ticket_status` | Write | **Yes** | Sets the approved status |
| `add_internal_note` | Write | **Yes** | Adds the approved note, once |

Arguments, rules and permissions of each tool are in [The MCP tools](docs/16-agent-workflow.md#5-the-mcp-tools).

## API example

Sign in as a support agent, create a ticket, let the agents work on it, and approve their plan:

```powershell
$api = "http://127.0.0.1:8000/api"
$json = "application/json"

$login = @{ email = "agent@example.com"; password = "YOUR_PASSWORD" } | ConvertTo-Json
$token = (Invoke-RestMethod "$api/auth/login" -Method Post -ContentType $json -Body $login).access_token
$auth = @{ Authorization = "Bearer $token" }

$new = @{ customer_name = "Ali Khan"; customer_email = "ali@example.com"
          subject = "Card payment declined"; description = "My card is declined when I pay." } | ConvertTo-Json
$ticket = Invoke-RestMethod "$api/tickets" -Method Post -Headers $auth -ContentType $json -Body $new

$run = Invoke-RestMethod "$api/workflows/tickets/$($ticket.id)" -Method Post -Headers $auth
$run.status                 # awaiting_approval, or escalated if the AI is not sure
$run.proposed_actions

$decision = @{ decision = "approve" } | ConvertTo-Json   # or reject, or request_changes with a note
Invoke-RestMethod "$api/workflows/$($run.run_id)/decision" -Method Post -Headers $auth -ContentType $json -Body $decision
Invoke-RestMethod "$api/workflows/$($run.run_id)/report" -Headers $auth

Invoke-RestMethod "$api/mcp/health" -Headers $auth       # is the tool server connected?
```

Starting a run calls your AI provider, which may cost money. All endpoints are in the [API documentation](docs/07-api-documentation.md).

## Demo

[The eight agent workflow scenarios](docs/12-testing.md#the-eight-agent-workflow-scenarios) gives the ticket text, the steps and the expected
result for each: success, several sources, not enough evidence, approval, rejection, tool server failure, permission denied, and recovery.

To check the same behaviour without a browser and without AI cost:

```powershell
python -m evaluation.agents
```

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
| [Agent workflow and MCP](docs/16-agent-workflow.md) | The agents, approvals, tools, failures and recovery |

## Tests

```powershell
pytest
```

The tests cover the agents, the MCP tools, access control, approvals and recovery. They need no database and no API key, and make no paid AI calls.

| Check | Result in December 2026 |
|---|---|
| `pytest` | 760 of 760 tests passed |
| `python -m evaluation.agents`, with prepared AI answers | 19 of 19 tasks passed, see the [report](evaluation/reports/agents.md) |

How the agents do with a real AI model has not been measured yet. More in [Testing](docs/12-testing.md).
