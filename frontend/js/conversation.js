// The conversation and history of one ticket. Shared by the customer's and the staff ticket pages,
// which both contain the elements used here (see index.html and my-tickets.html).
import {
  $, TICKETS_API, ago, clearMessage, dateTime, esc, formData, isStaff, request, session, showMessage, whileBusy,
} from "./common.js";

let current = null;  // the ticket on screen
let draft = null;  // the AI draft in the message box: { replyId, onSent }. Staff only.

const TEXT_LIMIT = 5000;  // of a normal message
const DRAFT_LIMIT = 10000;  // of an approved reply

// Puts an AI draft into the message box, where the agent can change it. Sending it also approves it.
export function useDraft(replyId, text, onSent) {
  draft = { replyId, onSent };
  const box = $("message-form").elements.body;
  box.maxLength = DRAFT_LIMIT;
  box.value = text;
  $("draft-note").hidden = false;
  box.focus();
}

export function dropDraft() {
  if (!draft) return;
  draft = null;
  $("message-form").reset();
  $("message-form").elements.body.maxLength = TEXT_LIMIT;
  $("draft-note").hidden = true;
}

// Whether the message box holds text that would be lost.
export const hasText = () => Boolean($("message-form").elements.body.value.trim());

export async function showConversation(ticket) {
  if (current?.id !== ticket.id) {
    // Never leave another ticket's messages or a half-written reply on screen.
    dropDraft();
    $("message-form").reset();
    $("messages").innerHTML = `<div class="skeleton tall"></div><div class="skeleton tall"></div>`;
    $("timeline").innerHTML = "";
    clearMessage("conversation-message");
  }
  current = ticket;
  const closed = ticket.status === "Closed";
  $("message-form").hidden = closed;
  $("closed-note").hidden = !closed;
  const url = `${TICKETS_API}/${ticket.id}`;
  try {
    const [messages, events] = await Promise.all([
      request("GET", `${url}/messages`), request("GET", `${url}/timeline`),
    ]);
    if (current.id !== ticket.id) return;  // another ticket was opened meanwhile
    // The ticket itself is the first message.
    const first = { from_staff: false, author_name: ticket.customer_name, body: ticket.description, created_at: ticket.created_at };
    $("messages").innerHTML = [first, ...messages].map(messageHtml).join("") +
      (messages.length ? "" : `<p class="muted">No replies yet.</p>`);
    $("timeline").innerHTML = events.map(eventHtml).join("") || `<li class="muted">No history was recorded.</li>`;
  } catch (err) {
    if (current.id !== ticket.id) return;
    $("messages").querySelectorAll(".skeleton").forEach(s => s.remove());
    showMessage("conversation-message", err.message, "error");
  }
}

function messageHtml(m) {
  const mine = m.from_staff === isStaff();
  return `
    <div class="chat ${mine ? "mine" : ""} ${m.from_staff ? "from-support" : "from-customer"}">
      <div class="chat-head">
        <strong>${esc(m.author_name)}</strong> <span class="badge ${m.from_staff ? "progress" : ""}">${m.from_staff ? "Support" : "Customer"}</span>
        <time title="${esc(dateTime(m.created_at))}">${esc(ago(m.created_at))}</time>
      </div>
      <div class="chat-body">${esc(m.body)}</div>
    </div>`;
}

function eventHtml(e) {
  const by = e.actor_name ? ` by ${esc(e.actor_name)}` : "";
  return `<li>${esc(e.detail)}<span class="muted">${by} · ${esc(dateTime(e.created_at))}</span></li>`;
}

$("message-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const ticket = current;
  clearMessage("conversation-message");
  whileBusy($("message-btn"), async () => {
    try {
      const { body } = formData(e.target);
      const used = draft;
      if (used) {
        await request("POST", `${TICKETS_API}/${ticket.id}/replies/${used.replyId}/approve`,
          { agent_name: session().name, final_response: body, send_to_customer: true });
      } else {
        await request("POST", `${TICKETS_API}/${ticket.id}/messages`, { body });
      }
      if (current.id !== ticket.id) return;
      dropDraft();
      e.target.reset();
      used?.onSent();
      await showConversation(ticket);
    } catch (err) {
      if (current.id === ticket.id) showMessage("conversation-message", err.message, "error");
    }
  });
});
