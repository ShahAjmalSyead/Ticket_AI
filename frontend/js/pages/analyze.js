import {
  $, TICKETS_API, clearMessage, definitionList, request, showMessage, ticketPicker, whileBusy, yesNo,
} from "../common.js";

let selectedId = null;

function render(t) {
  $("ticket-section").hidden = false;
  $("analysis-section").hidden = false;
  $("ticket-title").textContent = `Ticket #${t.id}: ${t.subject}`;
  $("ticket-body").innerHTML = definitionList([
    ["Customer", t.customer_name],
    ["Status", t.status],
    ["Description", t.description],
  ]);
  $("not-analyzed").hidden = t.category !== null;
  $("analysis-body").innerHTML = t.category === null ? "" : definitionList([
    ["Category", t.category],
    ["Priority", t.priority],
    ["Sentiment", t.sentiment],
    ["Summary", t.summary],
    ["Needs human escalation", yesNo(t.requires_escalation)],
    ["Suggested response", t.suggested_response],
  ]);
}

async function selectTicket(id) {
  selectedId = id;
  clearMessage("page-message");
  $("analyze-btn").disabled = !id;
  $("ticket-section").hidden = true;
  $("analysis-section").hidden = true;
  if (!id) return;
  try {
    const ticket = await request("GET", `${TICKETS_API}/${id}`);
    if (selectedId === id) render(ticket);
  } catch (err) {
    if (selectedId === id) showMessage("page-message", err.message, "error");
  }
}

$("analyze-btn").addEventListener("click", async (e) => {
  const id = selectedId;
  clearMessage("page-message");
  // The ticket cannot be changed while the AI works on it.
  $("ticket-select").disabled = true;
  await whileBusy(e.target, async () => {
    try {
      render(await request("POST", `${TICKETS_API}/${id}/analyze`));
      showMessage("page-message", "Analysis complete.", "ok");
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
  $("ticket-select").disabled = false;
});

ticketPicker($("ticket-select"), selectTicket)
  .catch(err => showMessage("page-message", err.message, "error"));
