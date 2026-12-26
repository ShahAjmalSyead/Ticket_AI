// The conversation and history of one ticket. Shared by the customer's and the staff ticket pages,
// which both contain the elements used here (see index.html and my-tickets.html).
import {
  $, TICKETS_API, clearMessage, dateTime, esc, formData, isStaff, request, showMessage, whileBusy,
} from "./common.js";

let current = null;  // the ticket on screen

export async function showConversation(ticket) {
  if (current?.id !== ticket.id) {
    // Never leave another ticket's messages or a half-written reply on screen.
    $("message-form").reset();
    $("messages").innerHTML = $("timeline").innerHTML = "";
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
    $("messages").innerHTML = messages.map(messageHtml).join("") || `<p class="muted">No messages yet.</p>`;
    $("timeline").innerHTML = events.map(eventHtml).join("") || `<li class="muted">No history was recorded.</li>`;
  } catch (err) {
    if (current.id === ticket.id) showMessage("conversation-message", err.message, "error");
  }
}

function messageHtml(m) {
  const mine = m.from_staff === isStaff();
  return `
    <div class="chat ${mine ? "mine" : ""}">
      <div class="chat-head">${esc(m.author_name)} · ${m.from_staff ? "Support" : "Customer"} · ${esc(dateTime(m.created_at))}</div>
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
      await request("POST", `${TICKETS_API}/${ticket.id}/messages`, formData(e.target));
      if (current.id !== ticket.id) return;
      e.target.reset();
      await showConversation(ticket);
    } catch (err) {
      if (current.id === ticket.id) showMessage("conversation-message", err.message, "error");
    }
  });
});
