# 9. Configuration and Environment Variables

Previous: [Database documentation](08-database-documentation.md) | [Documentation home](README.md) | Next: [User guide](10-user-guide.md)

## How settings are read

- Settings are defined in `app/core/config.py` and read once, when the server starts. **Restart the server after a change.**
- They come from environment variables, or from the file `.env` in the folder where the server is started. If both are set, the environment variable wins.
- `.env.example` is the template. Never commit `.env`.
- Upper and lower case do not matter.

**The server refuses to start when:**

- `DATABASE_URL` is missing
- a number setting is empty or not a number. To use the default, delete the line

A name the application does not know is ignored, so check the spelling if a setting has no effect.

## Database

| Variable | Required | Default | Purpose | Example |
|---|---|---|---|---|
| `DATABASE_URL` | **Yes** | - | PostgreSQL connection | `postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/ai_support` |

Special characters in the password must be URL-encoded, for example `@` as `%40`.

## AI provider

These are used when no saved model is in use on the AI providers page. A saved model takes priority.

| Variable | Required | Default | Purpose | Example |
|---|---|---|---|---|
| `LLM_PROVIDER` | No | `gemini` | `gemini`, `openai` or `anthropic`. Groq and others are set up on the page or through the API | `gemini` |
| `GEMINI_API_KEY` | **For uploads and search by meaning**, and if Gemini is used from `.env` | Empty | Gemini key | `YOUR_GEMINI_API_KEY` |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Gemini model | `gemini-3.5-flash-lite` |
| `OPENAI_API_KEY` | If OpenAI is used from `.env` | Empty | OpenAI key | `YOUR_OPENAI_API_KEY` |
| `OPENAI_MODEL` | No | `gpt-4.1-mini` | OpenAI model. The default is due to shut down on January 14, 2027 | `gpt-6.2-sol` |
| `ANTHROPIC_API_KEY` | If Anthropic is used from `.env` | Empty | Anthropic key | `YOUR_ANTHROPIC_API_KEY` |
| `ANTHROPIC_MODEL` | No | `claude-opus-5-5` | Anthropic model | `claude-opus-5-5` |

## Encryption

| Variable | Required | Default | Purpose | Example |
|---|---|---|---|---|
| `ENCRYPTION_KEY` | To save API keys in the application | Empty | Encrypts saved keys | `YOUR_FERNET_KEY` |

Create one with:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

**Keep a backup, separate from the database.** If this key is lost or changed, saved API keys cannot be read and must be entered again. See [Troubleshooting](14-troubleshooting.md#ai-providers).

## Sign-in

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `SECRET_KEY` | No, but recommended | A random key for each start | Signs the sign-in tokens. Without it, everybody has to sign in again after a restart |
| `ACCESS_TOKEN_HOURS` | No | `12` | How long a sign-in lasts |

Create a key with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## MCP tool server

Needed for the changes of the [agent workflow](16-agent-workflow.md). The application and the tool server read the same `.env`.

| Variable | Required | Default | Read by | Purpose |
|---|---|---|---|---|
| `MCP_SERVER_TOKEN` | For the workflow | Empty | Both | Shared secret. The tool server does not start without it |
| `MCP_SERVER_URL` | No | `http://127.0.0.1:8765/mcp` | Application | Where the tool server listens |
| `MCP_TIMEOUT_SECONDS` | No | `10` | Application | Longest wait for one tool call |
| `MCP_SERVICE_EMAIL`, `MCP_SERVICE_PASSWORD` | For the workflow | Empty | Tool server | Its own account, made with `scripts/create_staff.py --service` |
| `MCP_BACKEND_URL` | No | `http://127.0.0.1:8000` | Tool server | The application it calls |
| `MCP_BACKEND_TIMEOUT_SECONDS` | No | `10` | Tool server | Longest wait for the application |
| `MCP_HOST`, `MCP_PORT` | No | `127.0.0.1`, `8765` | Tool server | Its address. After a change, also change `MCP_SERVER_URL` |

## Reliability

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `LLM_TIMEOUT_SECONDS` | No | `30` | Longest wait for one AI call |
| `LLM_MAX_RETRIES` | No | `2` | Extra tries after a failed call |
| `LLM_RETRY_BACKOFF_SECONDS` | No | `0.5` | First wait between tries. It doubles each time |
| `LLM_RETRY_BUDGET_SECONDS` | No | `45` | No new retry starts after this time |
| `FALLBACK_LLM_PROVIDER` | No | Empty | Backup provider: `gemini`, `openai` or `anthropic`, with its key from `.env`. A backup chosen on the page is used first |

When a backup is used, the ticket text is sent to that provider too.

## Caching and rate limits

| Variable | Required | Default | Purpose | Example |
|---|---|---|---|---|
| `RATE_LIMIT_PER_MINUTE` | No | `30` | AI and search requests per minute from one client address | `30` |
| `REDIS_URL` | No | Empty | Shares the cache and rate limits between server processes. Empty: each process has its own | `redis://localhost:6379/0` |
| `CACHE_TTL_SECONDS` | No | `300` | How long search results are cached | `300` |

## Search

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `RETRIEVAL_TOP_K` | No | `4` | Passages considered for each grounded reply |
| `EMBEDDING_BATCH_SIZE` | No | `64` | Passages sent to Gemini at once during an upload |
| `EMBEDDING_MODEL` | No | `gemini-embedding-2` | Gemini model that makes the vectors. The question format is made for this model |
| `EMBEDDING_DIMENSIONS` | No | `768` | Numbers per vector |
| `EMBEDDING_MIN_SIMILARITY` | No | `0.56` | Similarity from which a passage counts as related. Higher: fewer unrelated passages, but more reworded questions are missed |
| `CHROMA_PATH` | No | `chroma_data` | Folder of ChromaDB. A relative path starts at the project folder. Use a folder that is not synchronised by OneDrive or Dropbox |

After a change of `EMBEDDING_MODEL` or `EMBEDDING_DIMENSIONS`, stop the server and run `python scripts/migrate_to_chroma.py`. For another model, also measure `EMBEDDING_MIN_SIMILARITY` again with `python -m evaluation.compare_retrieval`. Requests to Gemini use the time limit and retries set for the AI provider.

## Cost tracking

Set prices with **Set price** on the [AI providers page](10-user-guide.md#ai-providers). This variable is an alternative, for example for a model that is only set in `.env`.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `LLM_PRICING_JSON` | No | Empty | Prices in USD per million tokens, only used for models that have no price in the application |

```ini
LLM_PRICING_JSON={"YOUR_MODEL_ID": {"input_per_million": 0.4, "output_per_million": 1.6}}
```

The numbers are only an example. Use the current prices of your provider. If the text is not valid JSON, it is ignored and a warning is logged.

## Continuous integration

These are not read by the application. They are used by GitHub Actions and the scripts it runs.

| Name | Where | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | GitHub repository secret, **required** for CI to pass | Lets Gemini read the test output |
| `GEMINI_MODEL` | Set in `ci.yml` | Model used for this |
| `TEST_OUTPUT`, `REVIEW_FILE` | Optional | File names used by `scripts/ai_test_check.py` |
| `BASE_REF` | Optional | Branch that `scripts/ai_review.py` compares with |

## Limits fixed in the code

| Limit | Value | File |
|---|---|---|
| Upload size | 5 MB | `app/services/knowledge_service.py` |
| Passage length and overlap | 800 and 100 characters | `app/services/chunking.py` |
| AI tool rounds in an analysis | 3 | `app/services/llm_service.py` |
| Minimum share of key words from the sources | 40% | `app/services/text_metrics.py` |
| Cache entries in memory | 1,000 | `app/services/cache.py` |
