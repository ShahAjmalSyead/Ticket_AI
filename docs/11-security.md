# 11. Security

Previous: [User guide](10-user-guide.md) | [Documentation home](README.md) | Next: [Testing](12-testing.md)

> **Important:** the application has **no login**. Anyone who can open it can read all customer data, change settings and use the AI keys at your cost. Run it only on your own computer or a trusted network, or put a login in front of it. See [Deployment](13-deployment.md#protect-access).

This document first lists what exists, then what does not.

## Authentication and authorization

Not implemented. There are no users, passwords, sessions, roles or API tokens. The agent name on a review is typed in and is not proof of who approved it.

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
| Traces | Hold numbers, names of models and documents, and IDs. No customer text |
| Search cache | Holds company passages. The question is only part of a hash |

Customer data in the database is not encrypted by the application. How the AI provider stores what it receives depends on its terms, which you should check.

## Safety of AI replies

- A person must approve every reply, and the application cannot send anything.
- Replies must cite sources and pass [automatic checks](06-functional-documentation.md#63-grounded-replies).
- The AI can only use two tools, and both only read data. In an analysis it can read the subject and summary of another ticket.

## Environment variables

- `.env` is listed in `.gitignore`. `.env.example` holds placeholders only.
- CI reads its key from a GitHub secret.
- `scripts/ai_review.py` leaves `.env` files out of what it sends.

## Not implemented

| Missing | Consequence |
|---|---|
| Login and roles | Everyone who can connect has full access |
| HTTPS | Must be provided by a proxy |
| CSRF protection | A malicious website opened by an agent could trigger requests that need no body, such as starting an evaluation |
| Rate limits on other endpoints | Tickets and uploads can be created without limit |
| Security headers | Must be set by a proxy |
| Audit log | Only reply reviews record a name and time |
| Automatic deletion of old data | Customer data stays until it is deleted |
| Special handling of instructions hidden in tickets or documents | The review step is the safeguard |
| Virus scanning of uploads | Upload only trusted files |
| Changing the encryption key | Saved keys must be entered again |

The interactive API pages (`/docs`, `/redoc`) are open too.
