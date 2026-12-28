import {
  $, TICKETS_API, clearMessage, definitionList, esc, isStaff, request, showMessage, whileBusy,
} from "../common.js";

const MAX_TURNS = 20;  // how much of the conversation the server accepts
const EXAMPLES = isStaff()
  ? ["Which tickets are still open?", "Which tickets are escalated?", "What should I check when a card payment is declined?"]
  : ["What is the status of my tickets?", "How do I reset my password?", "I need help with a new problem"];

let turns = [];  // { role, text }, only kept on this page
let conversation = 0;  // goes up with every new conversation, so a late answer is not added to the wrong one

$("intro").textContent = isStaff()
  ? "Ask about the tickets you can open and the knowledge base. Nothing is changed until you confirm it."
  : "Ask about your tickets or get help. Nothing is sent to support until you confirm it.";
$("examples").innerHTML = EXAMPLES.map(text => `<button type="button" class="secondary small">${esc(text)}</button>`).join("");

function addBubble(role, text, sources = []) {
  const mine = role === "user";
  $("chat-log").insertAdjacentHTML("beforeend", `
    <div class="chat ${mine ? "mine" : ""}">
      <div class="chat-head">${mine ? "You" : "AI assistant"}</div>
      <div class="chat-body">${esc(text)}</div>
      ${sources.length ? `<div class="chat-head">Documents read: ${sources.map(esc).join(", ")}</div>` : ""}
    </div>`);
  $("chat-log").scrollTop = $("chat-log").scrollHeight;
}

function reset() {
  conversation += 1;
  turns = [];
  $("chat-log").innerHTML = "";
  $("examples").hidden = false;
  hideProposal();
  clearMessage("chat-message");
}

function hideProposal() {
  $("proposal").hidden = true;
  $("proposal").innerHTML = "";
}

async function send(text) {
  const mine = conversation;
  clearMessage("chat-message");
  hideProposal();
  $("examples").hidden = true;
  addBubble("user", text);
  const bubble = $("chat-log").lastElementChild;
  try {
    const history = turns.slice(-MAX_TURNS).map(t => ({ ...t, text: t.text.slice(0, 4000) }));
    const answer = await request("POST", "/api/chat", { message: text, history });
    if (mine !== conversation) return;
    turns.push({ role: "user", text }, { role: "assistant", text: answer.reply });
    addBubble("assistant", answer.reply, answer.sources);
    if (answer.proposal) showProposal(answer.proposal);
  } catch (err) {
    if (mine !== conversation) return;
    bubble.remove();  // it was not answered, so it goes back into the box
    $("chat-text").value = text;
    showMessage("chat-message", err.message, "error");
  }
}

// What each prepared change shows, and the normal endpoint that makes it after the person confirms.
const ACTIONS = {
  create_ticket: {
    title: "Create this ticket?", button: "Create ticket",
    fields: p => [["Subject", p.subject], ["Description", p.text]],
    run: p => request("POST", TICKETS_API, { subject: p.subject, description: p.text }),
    done: (p, result) => `Ticket #${result.id} was created.`,
  },
  send_message: {
    title: "Send this message to support?", button: "Send message",
    fields: p => [["Ticket", `#${p.ticket_id}`], ["Message", p.text]],
    run: p => request("POST", `${TICKETS_API}/${p.ticket_id}/messages`, { body: p.text }),
    done: p => `Your message was sent on ticket #${p.ticket_id}.`,
  },
  set_status: {
    title: "Change this ticket's status?", button: "Change status",
    fields: p => [["Ticket", `#${p.ticket_id}`], ["New status", p.status]],
    run: p => request("PATCH", `${TICKETS_API}/${p.ticket_id}`, { status: p.status }),
    done: p => `Ticket #${p.ticket_id} is now "${p.status}".`,
  },
  add_note: {
    title: "Add this internal note?", button: "Add note",
    fields: p => [["Ticket", `#${p.ticket_id}`], ["Note", p.text]],
    run: p => request("POST", `${TICKETS_API}/${p.ticket_id}/notes`, { text: p.text }),
    done: p => `The note was added to ticket #${p.ticket_id}.`,
  },
};

function showProposal(proposal) {
  const action = ACTIONS[proposal.action];
  $("proposal").innerHTML = `
    <strong>${esc(action.title)}</strong>
    <dl>${definitionList(action.fields(proposal))}</dl>
    <div class="actions">
      <button type="button" data-choice="confirm">${esc(action.button)}</button>
      <button type="button" class="secondary" data-choice="cancel">Cancel</button>
    </div>`;
  $("proposal").hidden = false;
  $("proposal").querySelector('[data-choice="confirm"]').onclick = (e) => whileBusy(e.target, async () => {
    const mine = conversation;
    $("send-btn").disabled = true;
    try {
      finish(mine, action.done(proposal, await action.run(proposal)), "ok");
    } catch (err) {
      if (mine === conversation) showMessage("chat-message", err.message, "error");
    } finally {
      $("send-btn").disabled = false;
    }
  });
  $("proposal").querySelector('[data-choice="cancel"]').onclick = () => finish(conversation, "Cancelled. Nothing was changed.", "warn");
}

// Also tells the AI what the person decided, so its next answer fits.
function finish(mine, text, tone) {
  if (mine !== conversation) return;
  hideProposal();
  showMessage("chat-message", text, tone);
  turns[turns.length - 1].text += `\n(${text})`;
}

$("chat-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("chat-text").value.trim();
  if (!text || $("send-btn").disabled) return;
  $("chat-text").value = "";
  whileBusy($("send-btn"), () => send(text));
});
// Enter sends, Shift+Enter starts a new line.
$("chat-text").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
  e.preventDefault();
  $("chat-form").requestSubmit();
});
$("examples").addEventListener("click", (e) => {
  if (e.target.tagName === "BUTTON" && !$("send-btn").disabled) whileBusy($("send-btn"), () => send(e.target.textContent));
});
$("clear-btn").addEventListener("click", reset);
