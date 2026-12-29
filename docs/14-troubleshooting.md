# 14. Troubleshooting and FAQ

Previous: [Deployment](13-deployment.md) | [Documentation home](README.md) | Next: [Future improvements](15-future-improvements.md)

Start with the exact message on screen, then look at the window where the server runs. The **Request traces** page shows the cause of failed AI requests.

## Installation

| Problem | Cause | Solution |
|---|---|---|
| `Activate.ps1 cannot be loaded because running scripts is disabled` | PowerShell's script policy | Run `Set-ExecutionPolicy -Scope Process RemoteSigned` in this window, then activate again. Or use `.venv\Scripts\python -m ...` without activating |
| `No module named ...` | Packages missing, or another Python is used | Activate `.venv`, then `pip install -r requirements.txt` |
| `SyntaxError` at `def save[T: ...]` | Python is older than 3.12 | Install Python 3.12 or newer |

## Starting the server

| Problem | Cause | Solution |
|---|---|---|
| `database_url Field required` | No `.env`, or the server was started in another folder | Create `.env`, and start from the project folder |
| `Extra inputs are not permitted` | `.env` holds an unknown name | Correct or remove that line. The message names it |
| `Input should be a valid integer` | A number setting is empty or wrong | Enter a number, or delete the line |
| `Could not import module "app.main"` | Wrong folder | Start from the project folder |
| The port is already in use | A server is already running on port 8000 | Stop it with Ctrl + C, or add `--port 8001` |

## Database

| Problem | Cause | Solution |
|---|---|---|
| `password authentication failed` | Wrong user or password in `DATABASE_URL` | Correct it. Write special characters URL-encoded |
| `database "ai_support" does not exist` | Not created yet | See [Installation](04-installation-and-setup.md#44-create-the-database) |
| `connection refused` | PostgreSQL is not running, or uses another port | Start it, or correct the port |
| `A database error occurred` on a page | Details are hidden from the browser | Check that PostgreSQL runs, then restart the server so tables are upgraded |

## AI providers

| Message | Cause | Solution |
|---|---|---|
| `The server is running an older version of the app` | The code was updated, but the server was not restarted | Stop the server, start it, reload the page |
| `... API key is not configured` | No model is in use, and `.env` has no key | Add a model on the **AI providers** page |
| `... rejected the API key` | Wrong key, or the placeholder from `.env.example` | Enter the right key with **Change key** |
| `... did not find the model` | Wrong model name, or the model was retired | Copy the model ID from the provider's documentation |
| `Your ... account has no credit left` | No credit or quota | Add credit with the provider |
| `... is limiting requests right now` | The provider's own limit | Wait, or set a backup model |
| `... did not answer in time` | Slow provider | Try again, or raise `LLM_TIMEOUT_SECONDS` |
| `Could not connect to ...` | No internet, a firewall, or a wrong address | Check the connection |
| `... did not accept the request` | The model may not support tool calling | Choose another model |
| `... returned an invalid response` | The model did not give the required JSON | Try again, or use a stronger model |
| `ENCRYPTION_KEY is not set on the server` | Missing setting | [Create a key](09-configuration.md#encryption) and restart |
| `ENCRYPTION_KEY is not a valid Fernet key` | Still the placeholder, or damaged | Create a new key |
| `Saved API key could not be decrypted with the current key` | `ENCRYPTION_KEY` was changed | Put the old key back. If it is lost, see below |

**If the encryption key is lost:** the AI providers page cannot load, because it cannot read the saved keys. Set a new `ENCRYPTION_KEY` and restart. Then, for each saved model that has its own key, send the API key again through [`PUT /api/llm/configurations/{config_id}`](07-api-documentation.md#put-apillmconfigurationsconfig_id). For a key shared by a provider, use [`PUT /api/llm/providers/{provider_id}`](07-api-documentation.md#put-apillmprovidersprovider_id). The IDs are in the tables `llm_provider_configs` and `llm_providers`.

## API and pages

| Problem | Cause | Solution |
|---|---|---|
| `429 Too many requests` | More than 30 AI or search requests in a minute | Wait for the seconds shown, or raise `RATE_LIMIT_PER_MINUTE` |
| `404 Not Found` on an address that should exist | Older server, or a typing error | Restart the server. Check `/docs` |
| `422` with a list | Invalid input | The list names each field |
| `409` on approving a reply | Someone reviewed it, or a newer draft replaced it | Reload the page |
| `409 The knowledge base is empty` | Evaluation without documents | Load the [sample documents](04-installation-and-setup.md#48-load-the-sample-documents-recommended) |
| A page looks old after an update | Browser cache | Press Ctrl + F5 |

## Documents and search

| Problem | Cause | Solution |
|---|---|---|
| `No readable text was found in the file` | A scanned PDF, or an empty file | Use a file with real text |
| `Text files must be saved as UTF-8` | Other text encoding | Save the file again as UTF-8 |
| `Password-protected PDFs are not supported` | Protected file | Remove the password |
| Replies are often "Not in knowledge base" | No document answers the question | Test on the **Search** page, then add the missing document |
| `The document was not saved. GEMINI_API_KEY is not set` | Vectors always need this key | Add it to `.env` and restart |
| `This document is already in the knowledge base` | Another document has the same text | Use **Update** on that document |
| "Search by meaning is not available right now" | Gemini or ChromaDB did not answer, or there are no vectors yet | Read the server's log. If it says that chunks have no vector, run the script below |
| `Another program is using the vector database` | The server and a script, or two servers, run at the same time | Stop one of them |
| `... knowledge chunks have no vector` in the log | Upgrade, a new embedding model, or a deleted ChromaDB folder | Stop the server and run `python scripts/migrate_to_chroma.py` |
| Replies often need review because sources disagree | Two documents contradict each other | Delete the outdated one. The sample documents contain such a conflict on purpose |

## Continuous integration

| Problem | Cause | Solution |
|---|---|---|
| Tests pass, but CI fails | `GEMINI_API_KEY` is not set as a repository secret, or Gemini failed | Add the secret, or run the job again |

## FAQ

**Does the application send replies to customers?**
Not by itself. A person approves the text and sends it into the conversation on the ticket, where the customer reads it. No email is sent.

**Can I use it without an AI provider?**
Tickets work. Search works by keywords only. Uploading documents, analysis, grounded replies and evaluation do not.

**How do I log in?**
Customers use **Log In**, and create their own account with **Sign Up**. Staff use **Admin Login**. While there is no administrator, the **Admin Login** tab shows a form to create the first one, if you open it on the computer that runs the application. Otherwise use `python scripts/create_staff.py`. The others are made on **Manage accounts**.

**Why is everyone signed out after a restart?**
`SECRET_KEY` is empty in `.env`, so a new one is made at each start. Set it to stay signed in.

**Where are my saved API keys?**
In your database, encrypted.

**Which model is used, the one in `.env` or the one on the page?**
The one marked "In use" on the page. Without one, `.env` is used.

**How do I use Anthropic Claude?**
Set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in `.env`, or save it [through the API](07-api-documentation.md#post-apillmconfigurations). After that it appears on the page.

**Why does the cost show "Pricing unavailable"?**
The model had no price when the request was made. Press **Set price** on the AI providers page. It applies to new requests only.

**Why is the cost different from my provider's bill?**
Discounts, taxes and failed calls are not included. See [Cost tracking](06-functional-documentation.md#611-cost-tracking).

**Can I delete a document that a reply cited?**
Yes. The draft keeps its own copy of the cited passage.

**Do I need Redis?**
No. It would share the cache and rate limits between server processes, but the application now runs as one process because of ChromaDB.
