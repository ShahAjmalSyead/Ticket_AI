import {
  $, ADMIN_API, AGENT_API, ASSIST_STATUS, STATUSES, TICKETS_API, ask, assigneeOptions, badge, clearMessage, dateTime,
  definitionList, esc, fillSelect, formData, isAdmin, loadAgents, overview, priorityBadge, request, searchFromUrl,
  setTicketInUrl, showMessage, statusBadge, ticketFromUrl, traceLink, whileBusy, yesNo,
} from "../common.js";
import { icon } from "../icons.js";
import { dropDraft, hasText, showConversation, useDraft } from "../conversation.js";
import { createQueue } from "../queue.js";

let selectedId = null;
let agents = [];  // who a ticket can be assigned to; only admins load this
let loaded = false;

if (!isAdmin()) $("page-title").textContent = "Assigned tickets";
$("delete-btn").hidden = $("assign-box").hidden = !isAdmin();
$("back-link").insertAdjacentHTML("afterbegin", icon("back"));
fillSelect($("status-select"), STATUSES);

// ---- The list ----

const queue = createQueue($("queue"), {
  status: "all", query: searchFromUrl(), onChange: loadTickets,
  onOpen(id) {
    setTicketInUrl(id, true);
    openTicket(id);
    scrollTo(0, 0);
  },
});

async function loadTickets() {
  try {
    const [tickets, { drafts }] = await Promise.all([request("GET", TICKETS_API), overview(loaded)]);
    loaded = true;
    queue.show({ tickets, drafts, agents });
  } catch (err) {
    queue.fail(err.message);
  }
}

// ---- One ticket ----

async function openTicket(id) {
  selectedId = id;
  clearMessage("details-message");
  clearMessage("list-message");
  try {
    const ticket = await request("GET", `${TICKETS_API}/${id}`);
    if (selectedId === id) renderDetails(ticket);  // otherwise another ticket was opened meanwhile
  } catch (err) {
    if (selectedId !== id) return;
    closeDetails();
    showMessage("list-message", err.message, "error");
  }
}

function closeDetails(push = false) {
  selectedId = null;
  setTicketInUrl(null, push);
  $("details").hidden = true;
  $("list-view").hidden = false;
  return loadTickets();
}

function renderDetails(t) {
  $("details").hidden = false;
  $("list-view").hidden = true;
  $("details-title").textContent = t.subject;
  $("status-select").value = t.status;
  $("analyze-link").href = `analyze.html?ticket=${t.id}`;
  $("assist-link").href = `assist.html?ticket=${t.id}`;
  $("workflow-link").href = `workflow.html?ticket=${t.id}`;
  $("details-body").innerHTML = [
    ["Ticket", `#${t.id}`],
    ["Status", statusBadge(t.status)],
    ["Priority", priorityBadge(t.priority)],
    ["Category", esc(t.category)],
    ["Assigned agent", esc(t.assigned_to_name || "Unassigned")],
    ["Accepted", esc(dateTime(t.accepted_at))],
    ["Customer", esc(t.customer_name)],
    ["Email", esc(t.customer_email)],
    ["Created", esc(dateTime(t.created_at))],
    ["Updated", esc(dateTime(t.updated_at))],
  ].map(([label, html]) => `<dt>${label}</dt><dd>${html}</dd>`).join("");
  $("not-analyzed").hidden = t.category !== null;
  $("analysis-body").innerHTML = t.category === null ? "" : definitionList([
    ["Sentiment", t.sentiment],
    ["Summary", t.summary],
    ["Needs human escalation", yesNo(t.requires_escalation)],
    ["First draft (not checked)", t.suggested_response],
  ]);
  $("escalated-info").hidden = !t.escalated_at;
  $("escalate-form").hidden = Boolean(t.escalated_at);
  $("escalation-text").textContent = `${t.escalation_reason || ""} (${dateTime(t.escalated_at)})`;
  $("accept-box").hidden = isAdmin() || Boolean(t.accepted_at);
  if (isAdmin()) $("assign-select").innerHTML = assigneeOptions(agents, t);
  showConversation(t);
  loadDraft(t);
  loadNotes(t.id);
}

// ---- The AI draft ----

// Shows the draft that waits for review (made on the Grounded replies page). It is never sent by itself.
async function loadDraft(ticket) {
  if ($("ai-draft").dataset.ticket !== String(ticket.id)) $("ai-draft").innerHTML = "";
  $("ai-draft").dataset.ticket = ticket.id;
  try {
    const replies = await request("GET", `${TICKETS_API}/${ticket.id}/replies`);
    if (selectedId !== ticket.id) return;
    renderDraft(replies.find(r => r.status === "pending"), ticket);
  } catch {
    if (selectedId === ticket.id) $("ai-draft").innerHTML = `<p class="muted">The AI draft could not be loaded.</p>`;
  }
}

function renderDraft(reply, ticket) {
  $("ai-draft").innerHTML = "";
  if (!reply) return;
  const a = reply.draft;
  const text = a.status === "insufficient_evidence" ? "" : (a.suggested_response || a.unverified_draft || "");
  const [state, tone] = ASSIST_STATUS[a.status] || [a.status, ""];
  $("ai-draft").innerHTML = `
    <div class="ai-draft">
      <div class="chat-head">
        ${badge(text ? "AI Draft — review before sending" : "AI Draft", "ai")} ${badge(state, tone)}
        ${a.confidence ? `<span>${esc(a.confidence)} confidence</span>` : ""}
      </div>
      <div class="chat-body">${text ? esc(text) : "The AI found no answer in the knowledge base. Please write the reply yourself."}</div>
      ${a.review_reasons.length ? `<ul class="reasons">${a.review_reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
      ${a.citations.length ? `<p class="muted">Sources: ${a.citations.map(c => `[S${esc(c.source_number)}] ${esc(c.title)}`).join(", ")}</p>` : ""}
      <div class="actions">
        ${text && ticket.status !== "Closed" ? `<button type="button" id="use-draft-btn">Use Draft</button>` : ""}
        <a class="button secondary" href="assist.html?ticket=${ticket.id}">Check sources or reject</a>
        <span class="muted">${traceLink(a.trace_id)}</span>
      </div>
    </div>`;
  $("ai-draft").querySelector("#use-draft-btn")?.addEventListener("click", async () => {
    if (hasText() && !await ask("Replace the text in the reply box with the AI draft?", "Replace")) return;
    // The [S1] source marks are for the agent only.
    if (selectedId === ticket.id) useDraft(reply.id, text.replace(/\s*\[S\d+\]/g, ""), () => loadDraft(ticket));
  });
}

$("drop-draft-btn").addEventListener("click", dropDraft);

// ---- Internal notes ----

async function loadNotes(id) {
  if ($("notes").dataset.ticket !== String(id)) {
    $("notes").innerHTML = "";
    $("note-form").reset();
    clearMessage("note-message");
  }
  $("notes").dataset.ticket = id;
  try {
    const notes = await request("GET", `${TICKETS_API}/${id}/notes`);
    if (selectedId !== id) return;
    $("notes").innerHTML = notes.map(n => `
      <div class="item">${esc(n.text)}
        <div class="muted">${n.run_id ? "AI workflow · " : ""}${esc(dateTime(n.created_at))}</div>
      </div>`).join("") || `<p class="muted">No notes yet.</p>`;
  } catch (err) {
    if (selectedId === id) showMessage("note-message", err.message, "error");
  }
}

$("note-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const id = selectedId;
  clearMessage("note-message");
  whileBusy($("note-btn"), async () => {
    try {
      await request("POST", `${TICKETS_API}/${id}/notes`, formData(e.target));
      if (selectedId !== id) return;
      e.target.reset();
      await loadNotes(id);
    } catch (err) {
      if (selectedId === id) showMessage("note-message", err.message, "error");
    }
  });
});

// ---- Assigning and accepting ----

$("assign-select").addEventListener("change", async (e) => {
  const id = selectedId;
  const agent_id = Number(e.target.value) || null;
  clearMessage("details-message");
  e.target.disabled = true;
  try {
    const ticket = await request("PUT", `${ADMIN_API}/tickets/${id}/assignment`, { agent_id });
    if (selectedId === id) {
      renderDetails(ticket);
      showMessage("details-message", agent_id ? `Assigned to ${ticket.assigned_to_name}.` : "The ticket is now unassigned.", "ok");
    }
  } catch (err) {
    if (selectedId === id) await openTicket(id);  // shows the agent who still has it
    showMessage("details-message", err.message, "error");
  } finally {
    e.target.disabled = false;
  }
});

// Changes the open ticket with one request, then shows the new state.
function change(button, method, path, body, done) {
  const id = selectedId;
  clearMessage("details-message");
  return whileBusy(button, async () => {
    try {
      const ticket = await request(method, path, body);
      if (selectedId !== id) return;
      renderDetails(ticket);
      showMessage("details-message", done, "ok");
    } catch (err) {
      if (selectedId === id) showMessage("details-message", err.message, "error");
    }
  });
}

$("accept-btn").addEventListener("click", (e) =>
  change(e.target, "POST", `${AGENT_API}/tickets/${selectedId}/accept`, undefined, "Ticket accepted."));
$("save-status-btn").addEventListener("click", (e) =>
  change(e.target, "PATCH", `${TICKETS_API}/${selectedId}`, { status: $("status-select").value }, "Status saved."));
$("resolve-btn").addEventListener("click", (e) =>
  change(e.target, "DELETE", `${TICKETS_API}/${selectedId}/escalation`, undefined, "Marked as handled."));
$("escalate-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await change($("escalate-btn"), "POST", `${TICKETS_API}/${selectedId}/escalation`, formData(e.target), "Ticket escalated.");
  if (e.target.hidden) e.target.reset();  // it worked, so the form is gone
});

$("delete-btn").addEventListener("click", async () => {
  const id = selectedId;
  if (!await ask(`Delete ticket #${id}? This cannot be undone.`, "Delete", true)) return;
  try {
    await request("DELETE", `${TICKETS_API}/${id}`);
    await closeDetails();
    showMessage("list-message", `Ticket #${id} deleted.`, "ok");
  } catch (err) {
    showMessage("details-message", err.message, "error");
  }
});

$("back-link").addEventListener("click", (e) => {
  if (e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  closeDetails(true);
});
$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, loadTickets));

// The ticket in the address, or the list if there is none.
function showView() {
  const id = ticketFromUrl();
  if (id) openTicket(id);
  else closeDetails();
}
addEventListener("popstate", showView);

if (isAdmin()) {
  try {
    agents = await loadAgents();
  } catch (err) {
    showMessage("list-message", err.message, "error");
  }
}
if (ticketFromUrl()) openTicket(ticketFromUrl());
else loadTickets();  // keeps the search words in the address
