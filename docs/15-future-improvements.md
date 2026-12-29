# 15. Future Improvements

Previous: [Troubleshooting](14-troubleshooting.md) | [Documentation home](README.md) | Next: [Agent workflow and MCP](16-agent-workflow.md)

> **Nothing in the "Suggestions" section exists today.** These are ideas based on the current code, not promises or plans.

## Known limitations today

- No password reset, limit on sign-in attempts, or full audit log.
- Search compares words. It misses questions that use completely different words from the document.
- The checks on replies compare words and figures, not meaning.
- Nobody is notified of an escalation.
- Customers read replies on their ticket. No email is sent.
- The ticket list has no pages and no text search.
- A document cannot be edited, and scanned PDFs cannot be read.
- Model prices are not updated automatically.
- Old traces, drafts and evaluation runs are not cleaned up.
- The clients for OpenAI, Groq and Anthropic have only been tested with simulated services.
- Package versions are not fixed.

## Suggestions

### High priority

| Suggestion | Why | Where to start |
|---|---|---|
| Limit on sign-in attempts | Makes guessing passwords slow | The rate limiter in `app/api/dependencies.py` |
| Use the signed-in name on reply reviews | Proves who approved a reply | `app/api/replies.py` |
| Fixed package versions | The same installation every time | `requirements.txt` |
| Choose a newer default OpenAI model | `gpt-4.1-mini` is due to shut down on January 14, 2027 | `app/core/config.py`, `.env.example` |
| Test every provider with a real key | Confirms what is now only simulated | The **Test** button, then one analysis and one reply |
| Repeat the evaluation | The saved report uses an older question set | `python -m evaluation.run_evaluation` |

### Quality of answers

| Suggestion | Why | Where to start |
|---|---|---|
| A reranking model | Judges the best passages again, so that off-topic questions get none | `HybridRetriever._rank` |
| A keyword index in the database | BM25 now reads every passage for each search | `KnowledgeRepository.search_corpus` |
| ChromaDB as a separate server | Several server processes | `app/core/chroma.py` |
| Cost of embeddings in Usage metrics | Shows the full cost | `gemini_embedder.py`, `tracing.py` |
| Scoring by an AI model, for example with RAGAS | Judges meaning, not words. Costs AI calls | `evaluation_service.py` |
| Text recognition for scanned PDFs | More documents become usable | `text_extraction.py` |

### Everyday use

| Suggestion | Why | Where to start |
|---|---|---|
| Notify someone of an escalation | Nobody has to watch the list | `Ticket.escalate` and the services that call it |
| Send approved replies by email | Saves copying. Must stay behind approval | `reply_review_service.py` |
| Pages, search and sorting in the ticket list | Needed as tickets grow | `TicketRepository.get_all`, `index.html` |
| Offer Anthropic Claude in the form | It is supported, but not in the list | `settings.html`, `settings.js` |

### Operation

| Suggestion | Why | Where to start |
|---|---|---|
| Docker files | Easier, repeatable installation | New files |
| Alembic migrations | Version history and a way back | Replace `app/core/migrations.py` |
| Health endpoint | Monitoring | `app/main.py` |
| Delete old traces and drafts | Limits growth, and helps with privacy rules | A scheduled script |
| Linter, type checker and coverage in CI | Finds problems earlier | `.github/workflows/ci.yml` |
| Tests with PostgreSQL and in a browser | Covers what is now checked by hand | `tests/`, CI |
| A licence file | Without one, it is unclear how others may use the code | Decision of the owner |
