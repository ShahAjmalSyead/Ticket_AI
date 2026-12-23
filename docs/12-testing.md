# 12. Testing

Previous: [Security](11-security.md) | [Documentation home](README.md) | Next: [Deployment](13-deployment.md)

There are two kinds of checks: **automated tests** show that the code works, and the **evaluation** measures how good the AI's answers are.

## Automated tests

- **Framework:** pytest, with FastAPI's test client.
- **Size:** 378 tests in 27 files. All pass.
- **No setup needed:** tests use an in-memory SQLite database, fake AI providers and `fakeredis`. They never touch your database and make no paid AI calls.

### Run the tests

| To run | Command |
|---|---|
| Everything | `pytest` |
| Everything, with test names | `pytest -v` |
| One file | `pytest tests/test_tickets.py` |
| Only tests whose name contains "escalated" | `pytest -k escalated` |
| Stop at the first failure | `pytest -x` |

### What is tested

| Kind | Subject | Files in `tests/` |
|---|---|---|
| Unit | Splitting and reading documents | `test_chunking.py`, `test_text_extraction.py` |
| Unit | Encryption | `test_encryption.py` |
| Unit | Search | `test_retrieval.py` |
| Unit | AI clients with fake connections | `test_gemini_client.py`, `test_openai_client.py`, `test_anthropic_client.py`, `test_provider_factory.py` |
| Unit | AI conversation and tools | `test_llm_service.py`, `test_support_tools.py` |
| Integration | Grounded replies with the real search | `test_grounded_assist.py` |
| Integration | Retries, backup, cache, limits, Redis | `test_resilience_cache_and_limits.py`, `test_reliability.py` |
| Integration | Prices and costs with OpenAI, Gemini and Groq | `test_cost_tracking.py` |
| Integration | Traces and evaluation | `test_tracing.py`, `test_evaluation.py` |
| API | Tickets, analysis and errors | `test_tickets.py`, `test_analysis.py`, `test_errors.py` |
| API | Documents and search | `test_knowledge_api.py`, `test_phase2_api.py`, `test_phase2_audit.py` |
| API | Reply review | `test_reply_review.py` |
| API | AI providers and database upgrades | `test_llm_config_api.py`, `test_llm_providers_api.py`, `test_provider_models.py` |
| Pages | Every page loads, is in the menu, and its script matches its HTML | `test_frontend.py` |

Some files mix unit and API tests. Shared setup is in `conftest.py` and `helpers.py`.

### Coverage

The tests run about **94%** of the lines in `app/`. The project includes no coverage tool, so this was measured once, in December 2026, with Python's built-in `sys.monitoring`. Another tool may count slightly differently.

| Folder | Lines run |
|---|---|
| `app/models`, `app/schemas` | 100% |
| `app/api` | 97% |
| `app/repositories` | 95% |
| `app/core`, `app/services` | 93% |
| `app/integrations` | 91% |

### Not covered by automated tests

- Real AI providers. The clients are tested with fake replies.
- A real Redis server.
- PostgreSQL. Its upgrade steps were tried by hand on a temporary database.
- Clicking through the pages in a browser. This was done by hand.

### Continuous integration

`.github/workflows/ci.yml` runs on every push to a branch other than `main`:

```mermaid
flowchart LR
    A["Push"] --> B["Install packages<br/>Python 3.14"] --> C["Run pytest"] --> D["Gemini reads<br/>the test output"] --> E{"PASS?"}
    E -->|yes| F["CI succeeds"]
    E -->|no| G["CI fails"]
```

The last step needs the repository secret `GEMINI_API_KEY`. Without it CI fails, even when all tests pass. CI does not merge or deploy anything.

## Evaluating answer quality

The evaluation asks 15 questions about the [sample documents](04-installation-and-setup.md#48-load-the-sample-documents-recommended) and scores the results.

| Command | What it does | AI calls |
|---|---|---|
| `python -m evaluation.run_evaluation` | Runs all questions with your AI provider, stores the run, and writes `evaluation/reports/latest.md` and `latest.json` | At least one per question. **May cost money** |
| `python -m evaluation.examples` | Shows what good and bad results look like, using prepared answers. Writes `evaluation/reports/examples.md` | None |

The first can also be started on the **Evaluation** page, or with `POST /api/evaluations/run`. Those store the run but write no report files.

The page shows the average of all stored runs. Every question of every run counts once, and questions where the AI failed are left out of the answer scores. A run made without the sample documents lowers the average too.

### Scores

| Score | Meaning |
|---|---|
| Precision@3 | Share of the top three passages that come from an expected document |
| Recall@3 | Share of the expected documents found in the top three |
| Context relevance | Share of the question's key words found in the top three passages |
| Answer rate | Share of questions that got a verified answer |
| Answer relevance | Share of the question's key words that the reply mentions |
| Faithfulness | Share of the reply's key words that are in the cited sources |
| Correctness | Word overlap between the reply and the reference answer (F1) |
| Abstention accuracy | Unanswerable questions that were correctly declined |
| Escalation accuracy | Questions with conflicting sources that were correctly sent to review |

**Read these with care.** They compare words, not meaning. An accurate reply in other words scores low.

### Labels

| Label | Meaning |
|---|---|
| `good` | Verified, with faithfulness of at least 0.8 and correctness of at least 0.3 |
| `weak_retrieval` | Not every expected document was found |
| `missed_answer` | The document was found, but no verified answer was given |
| `unsupported_answer` | A verified answer with low word overlap, or an answer where none was expected |
| `blocked_unsupported` | The reply was not supported, and the checks sent it to review |
| `correct_abstention`, `correct_escalation` | Correctly declined, or correctly sent to review |
| `failed` | The AI gave no usable answer. Not scored |

After three failures in a row, the remaining questions are not sent to the AI.

### Latest saved report

[`evaluation/reports/latest.md`](../evaluation/reports/latest.md) comes from a run with a Gemini model on an **earlier version** of the question set (13 questions). It has not been repeated since two harder questions were added and the averages changed.

| Score | In the report | Without declined questions, as calculated now |
|---|---|---|
| Precision@3 | 0.57 | 0.57 |
| Recall@3 | 1.00 | 1.00 |
| Answer rate | 0.62 | 0.62 |
| Answer relevance | 0.50 | 0.65 |
| Faithfulness | 0.57 | 0.74 |
| Correctness | 0.55 | 0.55 |
| Abstention accuracy | 1.00 | 1.00 |
| Escalation accuracy | 1.00 | 1.00 |

The four answers labelled `unsupported_answer` in that run are accurate replies in other words, which shows the limit of word-based scores. The two newer questions (`weak-bitcoin-checkout` and `weak-broken-parcel`) show questions that share too few words with the document that answers them.

## Demonstration scenarios

Try these with the sample documents loaded. Each one also has an automated test.

| Scenario | How to try it | Expected result | Test |
|---|---|---|---|
| Answer found | Ticket: "I cannot process a payment, my card is declined" | Answered with sources | `test_answer_with_citations_is_verified` |
| Several sources | "I was charged twice and want my money back" | More than one source found | `test_multiple_sources_are_both_cited` |
| No answer | "Do you give free flights to Paris?" | Not in knowledge base | `test_no_relevant_knowledge_abstains_and_does_not_invent_an_answer` |
| Conflicting documents | "What is the refund window for a delivered item?" | Needs human review | `test_conflicting_sources_are_flagged_not_chosen` |
| Provider failure | Set a backup, then break the main key | The backup answers | `test_fallback_answers_when_the_primary_keeps_failing` |
| Unreadable AI answer | Automated test only | Asked once more | `test_malformed_output_is_retried_once_and_then_accepted` |

Results with a real AI model can vary.
