# 16. Agent workflow and MCP tool server

This page explains how the AI agent workflow works, how it makes changes through the MCP tool server,
and how to start, stop and connect the parts.

## 1. The big picture

- **The app** (FastAPI) receives requests, runs the agent workflow, and stores tickets.
- **The workflow** (LangGraph) runs four agents, one after another. It pauses before any change.
- **The MCP tool server** (`support_mcp/`, a separate process) is the only way the workflow changes a ticket.
  It exposes a fixed list of tools and checks every write against the approval.
- **The backend rules still apply.** The MCP server signs in with its own service account, so the same
  permission checks that protect the website protect the tools.

## 2. The agents (LangGraph graph)

```mermaid
flowchart TD
    start([Start]) --> sup{Supervisor<br/>decides the next step}
    sup -- no evidence yet, rounds left --> res[Research agent<br/>searches the knowledge base]
    res --> sup
    sup -- evidence found --> ana[Analysis agent<br/>AI answer that must cite passages]
    ana --> sup
    sup -- confident enough --> exe[Execution agent<br/>proposes actions]
    exe --> wait[/PAUSE: waits for a support agent/]
    wait -- approve --> sup
    wait -- reject --> sup
    sup -- decision is approve, actions not all done --> app[Apply agent<br/>calls MCP tools one by one]
    app --> sup
    sup -- all approved actions made --> done([completed])
    sup -- rejected --> rej([rejected])
    sup -- not confident, no passages, or AI asks for a person --> esc([escalated])
    sup -- an error happened --> fail([failed])
```

| Agent | Reads | Writes | Can change a ticket? |
|---|---|---|---|
| Supervisor | Run state | Next step, final status | No |
| Research | Ticket subject and text | Evidence (passages) | No |
| Analysis | Ticket and evidence | Structured analysis (cause, confidence, sources) | No |
| Execution | Analysis | Proposed actions only | No |
| Apply | Approved proposals | Calls MCP tools | Yes, only after approval |

Rules the supervisor enforces (`app/workflows/routing.py`):
- Research is tried at most twice (`MAX_RESEARCH_ROUNDS = 2`).
- Confidence below 0.6, or the AI asking for a person, means escalation.
- An answer that cites no real passage is escalated.

## 3. An approval, step by step

```mermaid
sequenceDiagram
    participant Agent as Support agent (browser)
    participant API as FastAPI app
    participant WF as Workflow (LangGraph)
    participant MC as MCP client (in the app)
    participant MS as MCP server (own process)

    Agent->>API: POST /api/workflows/{run}/decision  approve
    API->>WF: resume the paused run
    WF->>MC: add_internal_note(ticket, text, run_id, key)
    MC->>MS: tool call with shared token
    MS->>API: GET /api/workflows/{run} as service account
    API-->>MS: decision approve, proposed actions
    MS->>API: POST /api/tickets/{id}/notes
    API-->>MS: created
    MS-->>MC: result
    WF->>MC: update_ticket_status(ticket, status, run_id)
    MC->>MS: tool call with shared token
    MS->>API: GET /api/workflows/{run} (check approval again)
    MS->>API: PATCH /api/tickets/{id}  status
    API-->>MS: updated
    MS-->>MC: result
    WF-->>API: run completed
    API-->>Agent: run with applied actions
```

The MCP server checks every write itself. Before a write it asks the backend for the run and requires:
1. the run exists;
2. the decision is `approve`;
3. the run is for this ticket;
4. the exact change (same action, ticket and value) was in the approved plan.

Anything else is refused, even if someone calls the tool directly.

## 4. Run status

```mermaid
stateDiagram-v2
    [*] --> running
    running --> awaiting_approval: proposals ready
    awaiting_approval --> running: approve (making changes)
    awaiting_approval --> rejected: reject
    awaiting_approval --> running: request changes (new analysis and plan)
    running --> completed: all approved changes made
    running --> escalated: not confident / no passages
    running --> failed: AI error or a change could not be made
    running --> failed: approved change refused or timed out
    running --> interrupted: the server stopped
    interrupted --> running: continue
    failed --> running: continue (only if the AI or tool server was unavailable)
```

When changes are requested, the analysis agent answers again with the reviewer's note, and the new plan waits
for a decision. This is possible three times. A decision names the plan version it is about, so nobody can
approve a plan they have not seen. Every decision is kept in `approvals`, with the name, time and note.

Staff use all of this on the **Agent workflow** page. Its log has step names, counts and error codes only,
never prompts, keys or customer details. Customers cannot reach any workflow endpoint.

## 5. The MCP tools

Every tool is listed in `support_mcp/catalog.py`. The server registers exactly these tools and no others.

| Tool | Read or write | Needs approval | Retry safe | Purpose |
|---|---|---|---|---|
| `get_ticket` | Read | No | Yes | Read one ticket |
| `list_tickets` | Read | No | Yes | List tickets; `escalated=true` for those waiting for a person |
| `search_knowledge_base` | Read | No | Yes | Search knowledge base passages |
| `get_ticket_history` | Read | No | Yes | Workflow runs and internal notes on a ticket |
| `update_ticket_status` | Write | Yes | Yes (same value twice leaves the same result) | Set a status that was approved |
| `add_internal_note` | Write | Yes | Yes (a repeated idempotency key adds the note once) | Add an approved internal note |

Tools that are **never** exposed: raw SQL, shell commands, file access, database credentials, API keys.
A test checks that no tool name suggests these.

Input rules: every argument is validated (types, lengths, allowed status values). A bad argument is
refused before any call is made to the backend.

## 6. Failures, timeouts and retries

| Situation | What happens |
|---|---|
| The AI does not answer | Bounded retries (`LLM_MAX_RETRIES`, `LLM_TIMEOUT_SECONDS`, `LLM_RETRY_BUDGET_SECONDS`), then the fallback, then `failed`. Can be continued |
| The MCP server, or the app behind it, is not running | Transient: tried again once more, then the run is `failed`. Can be continued |
| A call takes longer than `MCP_TIMEOUT_SECONDS` (default 10) | Transient: tried again once more, then `failed`. Can be continued |
| The server refuses a change (not approved, wrong ticket, not in plan) | Not retried; the run is `failed` with the reason |
| The first change works but the second fails | The run is `failed`; the first change stays, and it is never repeated |
| The server stops in the middle of a run | The run becomes `interrupted` and can be continued from its last saved step |
| It stops after a change was made | The `applied` list in the saved state stops it being made twice |
| It stops after a change, before that was saved | The change is sent again. This is harmless: a note key is stored once, and setting the same status again changes nothing |
| Two requests at the same moment | The run is reserved in the database (`busy_until`), so the second one gets `409` |

Only the apply step makes changes. Research and analysis never change tickets.

A write is sent again only if `support_mcp/catalog.py` marks its tool as `retryable`. Set it to `False` for a new
tool that is not harmless to repeat; the workflow then sends it once.

`busy_until` is four minutes after the latest step. A run can be continued once that time has passed, so
after a crash there can be a short wait. A continued run keeps its approval, and a plan nobody approved still waits.

### What is recorded

- **For each run:** start, end, current step, status, and every decision with name, time and note.
- **For each step:** agent, result, time and how long it took. For each tool call also the action and the try.
- **Failed tries** of the AI and the tools, and every time a run was interrupted or continued.
- **The final report:** ticket summary, task plan, sources, analysis, resolution, actions tried, decisions, outcome.

`app/core/redaction.py` removes emails, keys, passwords and long numbers from log lines. The log has no prompts,
customer names or messages. The saved workflow state does hold the ticket text, because the agents need it to continue.

## 7. Starting, stopping and connecting

Settings go in `.env` (see `.env.example`). The app and the server must use the same `MCP_SERVER_TOKEN`.

1. Create the account the server signs in as. `--service` lets it open every ticket; people who are agents only reach their own:
   ```powershell
   python scripts/create_staff.py --role support_agent --service --email mcp-service@example.com --name "Tool Service"
   ```
   Put its email and password in `MCP_SERVICE_EMAIL` and `MCP_SERVICE_PASSWORD`.
2. Start the app: `uvicorn app.main:app --port 8000` (or `--reload` while developing).
3. Start the tool server in a second terminal: `python -m support_mcp`.
   It listens on `http://127.0.0.1:8765/mcp` and refuses requests without the token.
4. Stop the tool server with `Ctrl+C` in its terminal. The workflow then reports a transient failure
   for any approved change until the server is started again.

## 8. Testing

```powershell
python -m pytest -q
```

- `tests/test_mcp.py`: the tool list and annotations, read and write checks, the token check, and a
  real HTTP call through the MCP SDK.
- `tests/test_workflow.py`: the apply step, refusals, retries and restart safety. The tools run in-process
  against the test database (`tests/mcp_helpers.py`).

## 9. Limitations (honest list)

- The workflow state is saved with LangGraph's PostgreSQL checkpointer. Its tables are created when the app
  starts. The automated tests use an in-memory saver, so PostgreSQL is only checked by running the app.
- The MCP server uses one shared token. There is no per-user token for the tools.
- A change made before a failure is kept; there is no automatic undo.
- Retention rules (30 days for workflow state and traces, 1 year for approval records) are **not
  implemented yet**. Nothing deletes old rows.
- The MCP server runs one process with the synchronous backend client; it is meant for local use.
