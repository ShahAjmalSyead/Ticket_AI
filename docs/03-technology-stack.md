# 3. Technology Stack

Previous: [System architecture](02-system-architecture.md) | [Documentation home](README.md) | Next: [Installation and setup](04-installation-and-setup.md)

**About versions.** `requirements.txt` lists most packages without version numbers, so a new installation gets the newest versions. The versions below are the ones installed in the development environment when this document was written (December 2026). All tests pass with them.

## Backend

| Technology | Version | Use in the project |
|---|---|---|
| Python | 3.14 (3.14.8 installed; CI uses 3.14) | Programming language. The code needs at least 3.12, because it uses the `def name[T]` syntax |
| FastAPI | 0.168.0 | Web framework: routes, dependencies, automatic API pages |
| Starlette | 1.10.0 | Installed with FastAPI. Serves the web pages and streams |
| Uvicorn | 0.56.0 | Runs the application |
| Pydantic | 2.14.4 | Checks requests, responses and AI answers |
| pydantic-settings | 2.16.4 | Reads settings from `.env` and the environment |
| email-validator | 2.4.0 | Checks customer email addresses |
| python-multipart | 0.0.37 | Reads file uploads |
| pypdf | 7.4.2 | Extracts text from PDF files |
| cryptography | 51.0.1 | Encrypts saved API keys (Fernet) |

## Frontend

| Technology | Version | Use in the project |
|---|---|---|
| HTML, CSS | No framework | One page per task, one shared style sheet |
| JavaScript modules | No framework, no build step | Page logic, with `fetch` for API calls |

A current browser is needed. The scripts use modules, `fetch` streams and `TextDecoderStream`. The project does not state a minimum browser version.

## Database and cache

| Technology | Version | Use in the project |
|---|---|---|
| PostgreSQL | 18 (18.6 client tools installed) | Main database. The project does not state a minimum version |
| ChromaDB | 1.5.9 | Vector database, inside the application, saved in a folder |
| SQLAlchemy | 2.1.10 | Tables and queries |
| psycopg | 3.3.10 | PostgreSQL driver |
| SQLite | Included with Python | Automated tests only, in memory |
| Redis | Optional. Client 8.2.1; server version not stated | Shared search cache and rate limits |

## AI services

| Technology | Version | Use in the project |
|---|---|---|
| Google Gemini | SDK `google-genai` 3.9.0 | Default provider. Default model `gemini-3.5-flash-lite` |
| OpenAI | Chat completions REST API | Default model `gpt-4.1-mini`. OpenAI has announced its shutdown for January 14, 2027, so set `OPENAI_MODEL` to a newer one |
| Groq | OpenAI-format REST API | Built-in provider. No default model |
| Anthropic Claude | SDK `anthropic` 2.23.0 | Default model `claude-opus-5-5` |
| LangGraph | 1.3.6 | Agent workflow: steps, routing, pause and resume |
| langgraph-checkpoint-postgres | 3.3.0 | Saves the workflow's progress in PostgreSQL |
| MCP Python SDK (`mcp`) | 1.30.0 | The tool server and its client |
| Gemini embeddings | `gemini-embedding-2`, 768 numbers per vector | Search by meaning |
| BM25 | Own code | Keyword search, and combining it with the search by meaning |

Providers change their models over time. Check the provider's documentation before relying on a default.

## Development tools

| Technology | Version | Use in the project |
|---|---|---|
| pytest | 9.2.0 | Automated tests |
| fakeredis | 2.41.0 | Imitates Redis in tests |
| httpx | 0.29.0 | Used by the test client, and by the OpenAI client in the application |
| Git and GitHub | - | Source code |
| GitHub Actions | `actions/checkout@v4`, `actions/setup-python@v5` | Runs the tests on every push to a branch other than `main` |

The project has no linter, formatter, type checker or Docker configuration.
