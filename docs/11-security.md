# 11. Security

Previous: [User guide](10-user-guide.md) | [Documentation home](README.md) | Next: [Testing](12-testing.md)

> **Important:** users sign in, but the application does not provide HTTPS. Without it, passwords can be read on the network. Add HTTPS before use outside your own computer. See [Deployment](13-deployment.md#protect-access).

This document first lists what exists, then what does not.

## Authentication and authorization

Passwords are stored as salted PBKDF2-SHA256 hashes. After sign-in, the browser sends a signed token that expires after `ACCESS_TOKEN_HOURS`. The role is **not** in the token: the server reads the account from the database on every request, so a role change or deactivation works at once.

| | Customer | Support agent | Administrator |
|---|---|---|---|
| Tickets they can open | Their own | Assigned to them | All |
| Support chatbot | Own tickets, public documents | Assigned tickets, all documents | All tickets and documents |
| Conversation with the other side | Yes | Yes | Yes |
| Status, escalation, AI tools, internal notes | No | Yes | Yes |
| Accept a ticket, own performance | No | Yes | No |
| Assign and delete tickets, statistics | No | No | Yes |
| Create, edit, deactivate and delete accounts | No | No | Yes |
| Documents and search | No | Yes | Yes |
| Request traces | No | Their tickets | All |
| Evaluation, usage metrics, prices, AI providers | No | No | Yes |

- The rules are dependencies in `app/api/access.py`, and `can_access` in `app/services/ticket_service.py` decides who may open a ticket. The pages hide what a role cannot use, but only for clarity.
- A ticket you may not open gives the same `404` as one that does not exist.
- Sign-up always creates a customer. The first administrator is made on the sign-in page. That form only works while there is no administrator, and only in a browser on the computer that runs the application. On a server without a browser, use `scripts/create_staff.py`. After that, administrators create others on **Manage accounts**.
- Administrators cannot change their own role, and cannot deactivate or delete themselves. So the last one cannot lock everybody out by accident.
- A new password ends all older sign-ins of that account.
- When an agent is deactivated or gets another role, their unfinished tickets become unassigned.
- The MCP tool server has its own account, made with `--service`. It can open every ticket, but cannot approve changes, write to customers or be assigned tickets.

The agent name on a reply review is typed in, and is not proof of who approved it.

## API keys

| Protection | Where |
|---|---|
| Saved keys are encrypted with Fernet, using `ENCRYPTION_KEY` from the environment | `app/core/encryption.py` |
| Responses show only the last four characters | `mask_secret` |
| A saved key is only sent to the address it was saved for. Changing the address needs the key again | `llm_config_service.py` |
| Keys are not written to logs or traces | `app/integrations/` |
| The key field on the page is a password field, and is cleared after saving | `frontend/js/pages/settings.js` |
| Rejected input is left out of validation errors, because it could be a key | `app/main.py` |

Keys in `.env` are plain text, so protect that file.

## Data validation

- Every request body is checked by Pydantic: required fields, lengths, email format and allowed values.
- AI answers are checked the same way. Unexpected values are refused.
- Uploads: allowed file types only, at most 5 MB, and the file name is stripped of folder paths.
- AI provider addresses must use `https://`. `http://` is accepted only for local and private addresses. Link-local addresses (where cloud servers keep secrets) and addresses with a login in them are refused.
- Database queries use SQLAlchemy with parameters, not text built from user input.
- The web pages escape text before showing it, so a ticket cannot run code in the browser.

## API protection

- AI, search and connection-test endpoints have a [rate limit](09-configuration.md#caching-and-rate-limits) for each client address. In Redis, the address is stored only as a hash.
- No CORS headers are sent, so browsers do not let other websites read the API.

## Error handling

- Clients get a short message, never a stack trace or database details.
- For AI provider errors, the provider's own text is neither shown nor logged, because it can repeat part of a key or request.
- Values are hidden in database error messages (`hide_parameters=True`).

## Protection of customer data

| Data | Handling |
|---|---|
| Customer name and email fields | Stored in the database. Not sent to the AI provider |
| Subject and description | Stored, and **sent to the AI provider**, including anything personal typed into them |
| Uploaded documents and search questions | Stored in PostgreSQL and in the ChromaDB folder, and **sent to Gemini** to make the vectors, with any AI provider. On the free tier, Google may use them to improve its products |
| Resolved tickets | The problem and support's answer can be **sent to the AI provider** as evidence for another ticket, without the customer's name, email and long numbers |
| Traces | Hold numbers, names of models and documents, and IDs. No customer text |
| Search cache | Holds company passages. The question is only part of a hash |

Customer data in the database is not encrypted by the application, and neither are the document texts in the ChromaDB folder. Give only the user that runs the server access to that folder. How the AI provider stores what it receives depends on its terms, which you should check.

## Safety of AI replies

- A person must approve every reply before the customer can read it on the ticket. The application sends no emails.
- Replies must cite sources and pass [automatic checks](06-functional-documentation.md#63-grounded-replies).
- In an analysis the AI can only use two tools, and both only read data. It can read the subject and summary of another ticket.
- The [support chatbot](06-functional-documentation.md#612-support-chatbot) reads with the permissions of the person who is chatting. It can only prepare a change, and that person has to confirm it.

## Environment variables

- `.env` is listed in `.gitignore`. `.env.example` holds placeholders only.
- CI reads its key from a GitHub secret.
- `scripts/ai_review.py` leaves `.env` files out of what it sends.

## Not implemented

| Missing | Consequence |
|---|---|
| Limit on sign-in attempts | Passwords can be guessed without a pause. Add a limit in the proxy |
| Password reset and email confirmation | A forgotten password needs a new account |
| HTTPS | Must be provided by a proxy |
| Rate limits on other endpoints | Tickets and uploads can be created without limit |
| Security headers | Must be set by a proxy |
| Full audit log | The ticket history records creation, status, assignment and acceptance. Creating, changing and deleting accounts is not recorded |
| Automatic deletion of old data | Customer data stays until it is deleted |
| Special handling of instructions hidden in tickets or documents | The review step is the safeguard |
| Virus scanning of uploads | Upload only trusted files |
| Changing the encryption key | Saved keys must be entered again |

The interactive API pages (`/docs`, `/redoc`) are open too.
