import {
  $, FINISHED, TICKETS_API, clearMessage, dateTime, definitionList, esc, request, setTicketInUrl, showMessage,
  statusBadge, ticketFromUrl, tiles, whileBusy,
} from "../common.js";
import { showConversation } from "../conversation.js";

// What each status means for the customer.
const STATUS_NOTES = {
  "Open": "We have received your ticket. Our support team will look at it.",
  "In Progress": "Our support team is working on your ticket.",
  "Under Review": "Your ticket is being reviewed. You do not have to do anything now.",
  "Needs Information": "We need more information from you. Please read the messages below and reply.",
  "Resolved": "Your ticket is resolved. If the problem comes back, write to us below.",
  "Closed": "This ticket is closed.",
};

let tickets = [];
let selectedId = null;

async function load() {
  clearMessage("list-message");
  try {
    tickets = await request("GET", TICKETS_API);
    render();
  } catch (err) {
    showMessage("list-message", err.message, "error");
  }
}

function render() {
  const finished = tickets.filter(t => FINISHED.includes(t.status)).length;
  $("summary").innerHTML = tiles([
    ["In progress or waiting", tickets.length - finished],
    ["Waiting for your reply", tickets.filter(t => t.status === "Needs Information").length],
    ["Resolved or closed", finished],
  ]);
  $("empty-note").hidden = tickets.length > 0;
  $("ticket-rows").innerHTML = [...tickets].reverse().map(t => `
    <tr class="clickable ${t.id === selectedId ? "selected" : ""}" data-id="${t.id}">
      <td>${esc(t.id)}</td>
      <td><button type="button" class="link">${esc(t.subject)}</button></td>
      <td>${statusBadge(t.status)}</td>
      <td>${esc(dateTime(t.created_at))}</td>
      <td>${esc(dateTime(t.updated_at))}</td>
    </tr>`).join("");
}

function open(id) {
  const ticket = tickets.find(t => t.id === id);
  selectedId = ticket ? id : null;
  setTicketInUrl(selectedId);
  $("details").hidden = !ticket;
  render();
  if (!ticket) return;
  $("details-title").textContent = `Ticket #${ticket.id}: ${ticket.subject}`;
  $("status-note").innerHTML = `<p>${statusBadge(ticket.status)} ${esc(STATUS_NOTES[ticket.status])}</p>`;
  $("status-note").classList.toggle("attention", ticket.status === "Needs Information");
  $("details-body").innerHTML = definitionList([
    ["Status", ticket.status],
    ["Description", ticket.description],
    ["Created", dateTime(ticket.created_at)],
  ]);
  showConversation(ticket);
  $("details").scrollIntoView({ block: "nearest" });
}

$("ticket-rows").addEventListener("click", (e) => {
  const row = e.target.closest("tr[data-id]");
  if (row) open(Number(row.dataset.id));
});
$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, async () => {
  await load();
  if (selectedId) open(selectedId);
}));

await load();
if (ticketFromUrl()) open(ticketFromUrl());
