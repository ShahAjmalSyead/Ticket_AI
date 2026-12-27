import {
  $, ADMIN_API, AGENT_API, TICKETS_API, agentOptions, ask, badge, clearMessage, dateTime, definitionList, esc, formData,
  isAdmin, loadAgents, request, setTicketInUrl, showMessage, statusBadge, ticketFromUrl, whileBusy, yesNo,
} from "../common.js";
import { showConversation } from "../conversation.js";

let selectedId = null;
let agents = [];  // who a ticket can be assigned to; only admins load this

if (!isAdmin()) $("page-title").textContent = "Assigned tickets";
$("delete-btn").hidden = $("assign-box").hidden = !isAdmin();

async function loadTickets() {
  clearMessage("list-message");
  try {
    renderTable(await request("GET", TICKETS_API + ($("escalated-only").checked ? "?escalated=true" : "")));
  } catch (err) {
    showMessage("list-message", err.message, "error");
  }
}

function renderTable(tickets) {
  const filtered = $("escalated-only").checked;
  $("empty-note").hidden = filtered || tickets.length > 0;
  $("no-escalated").hidden = !filtered || tickets.length > 0;
  $("ticket-rows").innerHTML = tickets.map(t => `
    <tr class="clickable ${t.id === selectedId ? "selected" : ""}" data-id="${t.id}">
      <td>${esc(t.id)}</td>
      <td>${esc(t.customer_name)}</td>
      <td><button type="button" class="link">${esc(t.subject)}</button></td>
      <td>${statusBadge(t.status)} ${t.escalated_at ? badge("Escalated", "warn") : ""}</td>
      <td>${esc(t.assigned_to_name || "Unassigned")}</td>
      <td>${esc(t.category)}</td>
      <td>${esc(t.priority)}</td>
    </tr>`).join("");
}

async function openTicket(id) {
  selectedId = id;
  clearMessage("details-message");
  try {
    const ticket = await request("GET", `${TICKETS_API}/${id}`);
    if (selectedId !== id) return;  // another ticket was opened meanwhile
    setTicketInUrl(id);
    renderDetails(ticket);
    await loadTickets();
    $("details").scrollIntoView({ block: "nearest" });
  } catch (err) {
    if (selectedId !== id) return;
    closeDetails();
    await loadTickets();
    showMessage("list-message", err.message, "error");
  }
}

function closeDetails() {
  selectedId = null;
  setTicketInUrl(null);
  $("details").hidden = true;
}

function renderDetails(t) {
  $("details").hidden = false;
  $("details-title").textContent = `Ticket #${t.id}: ${t.subject}`;
  $("status-select").value = t.status;
  $("analyze-link").href = `analyze.html?ticket=${t.id}`;
  $("assist-link").href = `assist.html?ticket=${t.id}`;
  $("workflow-link").href = `workflow.html?ticket=${t.id}`;
  $("details-body").innerHTML = definitionList([
    ["Customer", t.customer_name],
    ["Email", t.customer_email],
    ["Status", t.status],
    ["Support agent", t.assigned_to_name || "Unassigned"],
    ["Accepted", dateTime(t.accepted_at)],
    ["Description", t.description],
    ["AI category", t.category],
    ["AI priority", t.priority],
    ["AI sentiment", t.sentiment],
    ["AI summary", t.summary],
    ["Needs human escalation", yesNo(t.requires_escalation)],
    ["First draft (not checked)", t.suggested_response],
    ["Created", dateTime(t.created_at)],
  ]);
  $("escalated-info").hidden = !t.escalated_at;
  $("escalate-form").hidden = Boolean(t.escalated_at);
  $("escalation-text").textContent = `${t.escalation_reason || ""} (${dateTime(t.escalated_at)})`;
  $("accept-box").hidden = isAdmin() || Boolean(t.accepted_at);
  if (isAdmin()) renderAssignment(t);
  showConversation(t);
  loadNotes(t.id);
}

function renderAssignment(t) {
  // Keep an agent who was deactivated in the list, so the dropdown shows who has the ticket.
  const known = !t.assigned_to_id || agents.some(a => a.id === t.assigned_to_id);
  const choices = known ? agents : [...agents, { id: t.assigned_to_id, full_name: `${t.assigned_to_name} (not active)` }];
  $("assign-select").innerHTML = agentOptions(choices, t.assigned_to_id, "Unassigned");
}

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
    await loadTickets();
  } catch (err) {
    if (selectedId === id) await openTicket(id);  // shows the agent who still has it
    showMessage("details-message", err.message, "error");
  } finally {
    e.target.disabled = false;
  }
});

$("accept-btn").addEventListener("click", (e) => whileBusy(e.target, async () => {
  const id = selectedId;
  clearMessage("details-message");
  try {
    const ticket = await request("POST", `${AGENT_API}/tickets/${id}/accept`);
    if (selectedId === id) {
      renderDetails(ticket);
      showMessage("details-message", "Ticket accepted.", "ok");
    }
    await loadTickets();
  } catch (err) {
    showMessage("details-message", err.message, "error");
  }
}));

$("ticket-rows").addEventListener("click", (e) => {
  const row = e.target.closest("tr[data-id]");
  if (row) openTicket(Number(row.dataset.id));
});

$("refresh-btn").addEventListener("click", loadTickets);
$("escalated-only").addEventListener("change", loadTickets);

function changeEscalation(button, method, body, done) {
  const id = selectedId;
  clearMessage("details-message");
  return whileBusy(button, async () => {
    try {
      const ticket = await request(method, `${TICKETS_API}/${id}/escalation`, body);
      if (selectedId === id) {
        renderDetails(ticket);
        $("escalate-form").reset();
        showMessage("details-message", done, "ok");
      }
      loadTickets();
    } catch (err) {
      showMessage("details-message", err.message, "error");
    }
  });
}

$("escalate-form").addEventListener("submit", (e) => {
  e.preventDefault();
  changeEscalation($("escalate-btn"), "POST", formData(e.target), "Ticket escalated.");
});
$("resolve-btn").addEventListener("click", (e) =>
  changeEscalation(e.target, "DELETE", undefined, "Marked as handled."));

$("save-status-btn").addEventListener("click", (e) => whileBusy(e.target, async () => {
  const id = selectedId;
  clearMessage("details-message");
  try {
    const ticket = await request("PATCH", `${TICKETS_API}/${id}`, { status: $("status-select").value });
    if (selectedId === id) {
      renderDetails(ticket);
      showMessage("details-message", "Status saved.", "ok");
    }
    loadTickets();
  } catch (err) {
    showMessage("details-message", err.message, "error");
  }
}));

$("delete-btn").addEventListener("click", async () => {
  const id = selectedId;
  if (!await ask(`Delete ticket #${id}? This cannot be undone.`, "Delete", true)) return;
  try {
    await request("DELETE", `${TICKETS_API}/${id}`);
    closeDetails();
    await loadTickets();
    showMessage("list-message", `Ticket #${id} deleted.`, "ok");
  } catch (err) {
    showMessage("details-message", err.message, "error");
  }
});

if (isAdmin()) {
  try {
    agents = await loadAgents();
  } catch (err) {
    showMessage("list-message", err.message, "error");
  }
}
const initial = ticketFromUrl();
if (initial) openTicket(initial);
else loadTickets();
