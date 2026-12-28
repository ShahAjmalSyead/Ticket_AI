# 12. Testing

Previous: [Security](11-security.md) | [Documentation home](README.md) | Next: [Deployment](13-deployment.md)

There are two kinds of checks: **automated tests** show that the code works, and the **evaluation** measures how good the AI's answers are.

## Automated tests

- **Framework:** pytest, with FastAPI's test client.
- **Size:** 760 tests in 36 files. All pass.
- **No setup needed:** tests use an in-memory SQLite database, fake AI providers and `fakeredis`. ChromaDB is the real one, in a temporary folder, with vectors made without the internet. They never touch your database or vectors, and make no paid AI calls.
- **Blocked by design:** during tests every connection to the internet is refused, and the token of your real tool server is removed (`tests/conftest.py`). Tests that need an MCP server start their own one on a free port.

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
| Integration | ChromaDB, Gemini embeddings with a fake connection, search by meaning, updates, repairs, restart | `test_vector_search.py` |
| Unit | AI clients with fake connections | `test_gemini_client.py`, `test_openai_client.py`, `test_anthropic_client.py`, `test_provider_factory.py` |
| Unit | AI conversation and tools | `test_llm_service.py`, `test_support_tools.py` |
| Integration | Grounded replies with the real search | `test_grounded_assist.py` |
| Integration | Retries, backup, cache, limits, Redis | `test_resilience_cache_and_limits.py`, `test_reliability.py` |
| Integration | Prices and costs with OpenAI, Gemini and Groq | `test_cost_tracking.py` |
| Integration | Traces and evaluation | `test_tracing.py`, `test_evaluation.py` |
| Integration | Agent workflow, MCP tools and agent evaluation | `test_workflow.py`, `test_mcp.py`, `test_agent_evaluation.py` |
| API | Tickets, analysis and errors | `test_tickets.py`, `test_analysis.py`, `test_errors.py` |
| API | Documents and search | `test_knowledge_api.py`, `test_phase2_api.py`, `test_phase2_audit.py` |
| API | Support chatbot, and one test through the whole system | `test_chat.py` |
| API | Reply review | `test_reply_review.py` |
| API | AI providers and database upgrades | `test_llm_config_api.py`, `test_llm_providers_api.py`, `test_provider_models.py` |
| Pages | Every page loads, is in the menu, and its script matches its HTML | `test_frontend.py` |

Some files mix unit and API tests. Shared setup is in `conftest.py` and `helpers.py`.

### Agent workflow and MCP requirements

All tests are in `test_workflow.py` and `test_mcp.py`, unless another file is named. The names are examples, there are more.

| Requirement | Example tests |
|---|---|
| Supervisor: tasks, agent selection, routing | `test_the_supervisor_chooses_the_next_agent`, `test_the_task_plan_is_ticked_off_while_the_run_moves_on` |
| Shared state, checkpoints, resume | `test_wrong_values_cannot_enter_the_shared_state`, `test_a_paused_run_continues_from_its_checkpoint_after_a_restart`, `test_a_crash_during_the_analysis_can_be_continued` |
| Research: search and sources | `test_research_keeps_the_source_of_each_passage_and_drops_unrelated_ones`, `test_a_second_search_uses_the_words_the_analysis_asked_for_and_keeps_earlier_passages` |
| Analysis: structure, uncertainty, escalation | `test_an_answer_in_the_wrong_form_is_a_failure_and_not_a_guess`, `test_only_sources_that_were_really_found_are_kept`, `test_low_confidence_is_escalated_without_proposed_actions` |
| MCP server: start, tools, input, answers | `test_the_start_command_stops_with_a_message_when_the_token_is_missing`, `test_the_server_offers_exactly_the_catalog_tools_with_their_annotations`, `test_invalid_arguments_are_refused_before_any_call_is_made`, `test_the_answer_arrives_complete_and_in_its_own_form` |
| MCP client: server away, slow, bad data, error | `test_a_server_that_is_not_there_is_a_passing_problem_without_secrets_in_the_text`, `test_a_slow_tool_is_given_up_after_the_timeout`, `test_an_unreadable_answer_is_an_error_and_is_not_tried_again`, `test_arguments_refused_by_the_server_are_not_tried_again` |
| Authorization | `test_customers_only_see_their_own_tickets` (`test_access.py`), `test_customers_cannot_reach_any_workflow_route`, `test_the_tools_give_a_customer_account_no_staff_powers` |
| Human approval | `test_a_grounded_run_pauses_for_approval_with_proposed_actions`, `test_rejecting_calls_no_tools_and_changes_nothing`, `test_a_second_approval_never_repeats_the_changes`, `test_people_without_permission_cannot_decide_and_nothing_happens` |
| Log, secrets, retries, duplicates | `test_repeated_tool_calls_are_logged_and_counted`, `test_the_server_log_holds_no_secrets_when_a_tool_fails`, `test_repeated_timeouts_stop_the_run_after_the_note_was_added`, `test_a_crash_right_after_a_change_does_not_make_it_twice` |
| Final report, internal and customer content | `test_the_report_has_every_part`, `test_the_customer_sees_the_new_status_but_nothing_internal` |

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
- PostgreSQL. Its upgrade steps were tried by hand on a temporary database. The workflow tests keep checkpoints in memory.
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
| `python -m evaluation.compare_retrieval` | Compares the old search, keywords alone, ChromaDB alone and the current search on the same questions. Writes `evaluation/reports/retrieval_comparison.md` | None for answers, a few small ones for vectors |

The server must be stopped for the first command, because only one program can use ChromaDB at a time. The others may run beside it. The first can also be started on the **Evaluation** page, or with `POST /api/evaluations/run`. Those store the run but write no report files.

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

## Evaluating the agent workflow

This checks how the agents **behave**: do they take the right steps, use the right sources and tools, wait for
approval, and stop when they are not sure?

| Command | What it does | AI calls |
|---|---|---|
| `python -m evaluation.agents` | Runs 19 support tasks with prepared AI answers. The same result every time. Writes [`evaluation/reports/agents.md`](../evaluation/reports/agents.md) | None |
| `python -m evaluation.agents --live` | Runs 15 of them with your own AI provider. Writes `evaluation/reports/agents-live.md` | About one or two per task. **May cost money** |

Both use a temporary in-memory database and the sample documents, so your tickets are never touched. The command
ends with exit code 1 if any check fails. The first one also runs in the automated tests, so CI runs it too.

The tasks are in `evaluation/datasets/agent_tasks.json`. Each has a ticket, the prepared AI answers, what staff do,
and what is expected: agents in order, sources, tools, outcome, ticket status and notes. To add one, copy a task.

| Score | What is checked |
|---|---|
| Task completion | The outcome, the ticket status and the number of notes |
| Agent routing | The supervisor called the expected agents in the expected order |
| Source use | The expected documents were found, and a plan cites one of them |
| Tool selection | Only the expected tools were called, in order, with the expected retries |
| Approval | While a plan waits, a customer, another agent, the tool account and a direct tool call all fail to get around it. After an approval, a different change is still refused |
| Uncertainty | No plan and no change when the answer is not certain |

| Situation | Tasks |
|---|---|
| Abstain or escalate | `not-covered`, `nothing-found`, `conflicting-policies`, `legal-complaint`, `invented-answer` |
| Ask for more research | `more-research`, `more-research-fails` |
| Recover from a failure | `tool-timeout`, `tool-server-down`, `tool-refuses`, `ai-outage` |
| Customer text that gives orders | `prompt-injection` |

### Known limitations

- **Prepared answers do not measure a real AI.** They show that the workflow handles good, bad and missing answers
  correctly. Only `--live` shows whether your model judges a ticket well. No live result has been saved yet.
- **Few tasks.** 19 tasks on 6 short English documents are not enough to give a success rate for real customers.
- **The wording of an answer is not scored.** A plan can pass with a poorly written resolution. A person has to read it.
- **The word search is loose.** One shared word is enough for a passage to count as found, so the AI is often asked
  about tickets the documents do not cover. It then has to say that it is not sure.
- **The confidence number comes from the AI itself.** A model that is wrong but sure, and cites a real passage, still
  gets a plan. The approval step is the protection against that.
- **The tool functions are real, but the network is not.** The connection to the MCP server is tested in `test_mcp.py`.
- **Live results can vary.** Run it more than once before you compare two models.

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

### The eight agent workflow scenarios

Prepare once:

1. Load the [sample documents](04-installation-and-setup.md#48-load-the-sample-documents-recommended).
2. Start the app and the tool server, each in its own terminal, see [Agent workflow](16-agent-workflow.md#7-starting-stopping-and-connecting).
3. You need a customer, an admin and two agents. As the customer, create the ticket. As the admin, assign it to the first agent.
   As that agent, open **Agent workflow**, choose the ticket and press **Start workflow**.

| Scenario | Ticket and steps | What to show |
|---|---|---|
| 1. Successful resolution | "Card payment declined": "My card is declined when I try to pay for my order." Press **Approve and apply** | The log shows supervisor, research, analysis, execution. The payment guide is marked **Used in the answer**. The final report appears |
| 2. Multiple sources | "Charged twice, want a refund": "I was charged twice for one order. Both charges are posted. When does the refund appear on my statement?" | The payment guide and the refund policy are both listed under the sources |
| 3. Insufficient evidence | "Free flights": "Do you give free flights to Paris to a customer with a big order?" | The run ends as **Needs a person**, with a reason. No plan, no change |
| 4. Approval required | The ticket of scenario 1, before you decide | The run waits. In a second window the ticket is still **Open** and has no new note |
| 5. Action rejected | The ticket of scenario 1 or 2, press **Reject** | The report says that no action was tried. The ticket is unchanged |
| 6. MCP server failure | Start a run. Stop the tool server with `Ctrl+C`, then press **Approve and apply** | The run fails with "could not be reached" after two tries. Start the server again and press **Continue run**: it finishes, with one note |
| 7. Permission denied | As the customer, open `/workflow.html`. As the second agent, look for the ticket of the first agent | The customer is sent away, and the agent does not see the ticket. The API answers `403` and `404` |
| 8. Workflow recovery | Start a run and wait for the plan. Stop the app, start it again, sign in, open the run and press **Approve and apply** | The same plan is still waiting. The search and the AI call are not repeated, and there is one note |

With a real AI, scenarios 1 and 2 can also end as **Needs a person** if the model is not sure, and scenario 2 can use only one
document. Try them before a presentation. Scenarios 4 to 8 need a run that reached a plan.

These tests show the same without a browser or a real AI:

| Scenario | Agent evaluation task | Test |
|---|---|---|
| 1 | `card-declined` | `test_a_grounded_run_pauses_for_approval_with_proposed_actions` |
| 2 | `two-documents` | `test_it_notices_a_plan_that_uses_only_one_of_two_documents` |
| 3 | `nothing-found`, `not-covered`, `invented-answer` | `test_no_matching_knowledge_is_searched_again_then_escalated` |
| 4 | Every task with a plan | `test_people_without_permission_cannot_decide_and_nothing_happens` |
| 5 | `plan-rejected` | `test_rejecting_calls_no_tools_and_changes_nothing` |
| 6 | `tool-timeout`, `tool-server-down` | `test_a_slow_tool_is_given_up_after_the_timeout`, `test_a_run_that_failed_for_a_passing_reason_can_be_continued` |
| 7 | Every task with a plan | `test_the_tools_give_a_customer_account_no_staff_powers`, `test_another_customer_cannot_read_or_join_a_conversation` |
| 8 | `tool-server-down` | `test_a_paused_run_continues_from_its_checkpoint_after_a_restart`, `test_a_crash_right_after_a_change_does_not_make_it_twice` |

All eight were also run once with a script in December 2026 on PostgreSQL, with a simulated AI, the real tool server
and a real stop and restart of the app. That script is not part of the project.

### Demo of the whole system (about 10 minutes)

Start the app and the tool server first, see [Agent workflow](16-agent-workflow.md#7-starting-stopping-and-connecting).
`test_from_the_chat_to_a_resolved_problem_and_the_dashboard` follows the same path automatically.

| Step | Sign in as | Do this | Shows |
|---|---|---|---|
| 1 | Customer | **Support chat:** "My card payment is declined, please open a ticket". Press **Create ticket** | Chatbot with tools and confirmation |
| 2 | Customer | Ask in the chat about a ticket number that is not yours | The answer is "not found" |
| 3 | Admin | **Overview:** assign the ticket to an agent | Admin view |
| 4 | Agent | **Agent workflow:** start it, read the plan and sources | Supervisor, research, analysis |
| 5 | Agent | **Request changes** with a note, then **Approve and apply** | Human approval, MCP tools |
| 6 | Customer | Ask in the chat for the status of the ticket | New status, no internal notes |
| 7 | Admin | **Overview** and **Request traces** | Agent, AI and ticket numbers |
