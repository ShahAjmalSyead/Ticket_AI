import {
  $, ASSIST_STATUS, TICKETS_API, badge, clearMessage, dateTime, definitionList, esc, formData, request, requestStream,
  showMessage, ticketPicker, traceLink, whileBusy, yesNo,
} from "../common.js";

let selectedId = null;

const STEPS = {
  searching: "Searching the knowledge base...",
  drafting: "Writing a reply from the sources...",
  redrafting: "The answer was unreadable. Asking the AI once more...",
};

async function selectTicket(id) {
  selectedId = id;
  clearMessage("page-message");
  $("assist-btn").disabled = !id;
  // Never leave another ticket's draft on screen, where it could be approved by mistake.
  hideDraft();
  $("history-section").hidden = true;
  $("ticket-description").hidden = true;
  if (!id) return;
  try {
    const ticket = await request("GET", `${TICKETS_API}/${id}`);
    if (selectedId !== id) return;
    $("ticket-description").textContent = ticket.description;
    $("ticket-description").hidden = false;
    await loadReplies(id);
  } catch (err) {
    if (selectedId === id) showMessage("page-message", err.message, "error");
  }
}

function hideDraft() {
  $("draft-section").hidden = true;
  $("draft-section").innerHTML = "";
}

// Shows the draft still waiting for review (if any) and the past decisions.
async function loadReplies(id) {
  const replies = await request("GET", `${TICKETS_API}/${id}/replies`);
  if (selectedId !== id) return;
  const pending = replies.find(r => r.status === "pending");
  if (pending) renderDraft({ ...pending.draft, reply_id: pending.id });

  const reviewed = replies.filter(r => r.status === "approved" || r.status === "rejected");
  $("history-section").hidden = reviewed.length === 0;
  $("reply-history").innerHTML = reviewed.map(r => `
    <div class="item">
      ${badge(r.status, r.status === "approved" ? "good" : "bad")}
      ${r.sent_at ? badge("sent to customer", "good") : ""}
      by ${esc(r.reviewed_by)} <span class="muted">${esc(dateTime(r.reviewed_at))}</span>
      ${r.final_response ? `<div class="reply">${esc(r.final_response)}</div>` : ""}
      ${r.review_note ? `<div class="muted">Note: ${esc(r.review_note)}</div>` : ""}
    </div>`).join("");
}

function renderDraft(a) {
  const [statusText, tone] = ASSIST_STATUS[a.status] || [a.status, ""];
  let reply = `<p class="muted">No reply is offered. Please answer this ticket by hand.</p>`;
  if (a.suggested_response) {
    reply = `<div class="reply">${esc(a.suggested_response)}</div>`;
  } else if (a.unverified_draft) {
    reply = `<div class="reply unverified"><strong>Unverified draft. Do not send without checking the sources.</strong>\n\n${esc(a.unverified_draft)}</div>`;
  }
  const reasons = a.review_reasons.map(r => `<li>${esc(r)}</li>`).join("");
  const citations = a.citations.map(c => `
    <div class="citation">
      <strong>[S${esc(c.source_number)}] ${esc(c.title)}</strong>
      <div class="muted">${esc(c.filename)}${c.relevance_score == null ? "" : ` · match ${c.relevance_score.toFixed(2)}`}</div>
      <div class="excerpt">${esc(c.excerpt)}</div>
    </div>`).join("");

  $("draft-section").innerHTML = `
    <h2>Suggested reply ${badge(statusText, tone)}</h2>
    ${reply}
    ${reasons ? `<ul class="reasons">${reasons}</ul>` : ""}
    ${citations ? `<h3>Sources</h3>${citations}` : ""}
    <h3>AI assessment</h3>
    <dl>${definitionList([
      ["Category", a.category],
      ["Priority", a.priority],
      ["Sentiment", a.sentiment],
      ["Confidence", a.confidence],
      ["Escalation recommended", yesNo(a.escalation_recommended)],
    ])}</dl>
    ${reviewForm(a)}
    <p class="muted">${traceLink(a.trace_id)} · ${esc(a.provider)} ${esc(a.model)} · ${esc(a.prompt_version)}</p>`;
  $("draft-section").hidden = false;
}

// The agent edits this text and approves it. The [S1] source marks are for the agent
// only, so they are left out of the customer's reply.
function reviewForm(a) {
  const draft = a.status === "insufficient_evidence" ? "" : (a.suggested_response || a.unverified_draft || "");
  const text = draft.replace(/\s*\[S\d+\]/g, "");
  return `
    <form id="review-form" data-reply-id="${a.reply_id}">
      <h3>Agent review</h3>
      <label>Reply to the customer
        <textarea name="final_response" maxlength="10000" placeholder="Write the reply yourself">${text ? esc(text) : ""}</textarea>
      </label>
      <div class="form-grid">
        <label>Your name
          <input name="agent_name" required maxlength="100" />
        </label>
        <label>Note (saved only when you reject)
          <input name="note" maxlength="1000" />
        </label>
      </div>
      <div class="actions">
        <button type="submit" value="send">Approve and send to customer</button>
        <button type="submit" value="approve" class="secondary">Approve only</button>
        <button type="submit" value="reject" class="danger">Reject draft</button>
      </div>
    </form>`;
}

// Shows each step while the AI works, then the reply as it arrives. Returns the full result.
async function streamDraft(id) {
  const progress = $("assist-progress");
  let result = null;
  let text = "";
  progress.textContent = STEPS.searching;
  progress.hidden = false;
  try {
    await requestStream(`${TICKETS_API}/${id}/assist/stream`, {}, (event, data) => {
      if (event === "progress") progress.textContent = STEPS[data.step] || data.step;
      else if (event === "token") progress.textContent = text += data.text;
      else if (event === "done") result = data;
      else if (event === "error") throw new Error(data.detail);
    });
  } finally {
    progress.hidden = true;
  }
  if (!result) throw new Error("The connection ended before the reply was complete. Please try again.");
  return result;
}

$("assist-btn").addEventListener("click", async (e) => {
  const id = selectedId;
  clearMessage("page-message");
  hideDraft();
  // The ticket cannot be changed while the AI works on it.
  $("ticket-select").disabled = true;
  await whileBusy(e.target, async () => {
    try {
      const result = await streamDraft(id);
      renderDraft(result);
      if (result.escalation_recommended) {
        showMessage("page-message", "A person should handle this case. The ticket is now on the escalated list.", "warn");
      }
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
  $("ticket-select").disabled = false;
});

$("draft-section").addEventListener("submit", async (e) => {
  e.preventDefault();
  clearMessage("page-message");
  const id = selectedId;
  const form = e.target;
  const button = e.submitter;
  const send = button.value === "send";
  const approve = send || button.value === "approve";
  const data = formData(form);
  if (approve && !data.final_response.trim()) {
    showMessage("page-message", "Write the reply before approving it.", "error");
    $("page-message").scrollIntoView({ block: "center" });
    return;
  }
  const body = approve
    ? { agent_name: data.agent_name, final_response: data.final_response, send_to_customer: send }
    : { agent_name: data.agent_name, note: data.note || null };
  await whileBusy(button, async () => {
    try {
      await request("POST", `${TICKETS_API}/${id}/replies/${form.dataset.replyId}/${approve ? "approve" : "reject"}`, body);
      if (selectedId !== id) return;
      hideDraft();
      showMessage("page-message", send
        ? "Reply approved and sent. The customer can read it on their ticket."
        : approve
        ? "Reply approved. It has not been sent: copy it from the review history and send it on the ticket page."
        : "Draft rejected.", "ok");
      await loadReplies(id);
    } catch (err) {
      if (selectedId === id) showMessage("page-message", err.message, "error");
    }
  });
  $("page-message").scrollIntoView({ block: "center" });
});

ticketPicker($("ticket-select"), selectTicket)
  .catch(err => showMessage("page-message", err.message, "error"));
