import {
  $, TICKETS_API, ask, badge, clearMessage, dateTime, definitionList, esc, formData, request, setTicketInUrl,
  showMessage, ticketFromUrl, whileBusy, yesNo,
} from "../common.js?v=2";

let selectedId = null;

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
      <td>${badge(t.status)} ${t.escalated_at ? badge("Escalated", "warn") : ""}</td>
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
  $("details-body").innerHTML = definitionList([
    ["Customer", t.customer_name],
    ["Email", t.customer_email],
    ["Status", t.status],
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
}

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

const initial = ticketFromUrl();
if (initial) openTicket(initial);
else loadTickets();
