import {
  $, FINISHED, TICKETS_API, ago, clearMessage, dateTime, esc, hours, kpis, overview, request, searchFromUrl, session,
  setTicketInUrl, showMessage, skeletonCards, skeletonRows, statusBadge, ticketFromUrl, whileBusy,
} from "../common.js";
import { icon } from "../icons.js";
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

// The filter buttons above the list, and the statuses that each one shows.
const TABS = {
  "All": null,
  "Open": ["Open"],
  "In progress": ["In Progress", "Under Review", "Needs Information"],
  "Resolved": FINISHED,
};

let tickets = null;
let tab = "All";

$("greeting").textContent = `Welcome back, ${session()?.name || "customer"}`;
$("back-link").insertAdjacentHTML("afterbegin", icon("back"));
$("list-search").value = searchFromUrl();
$("summary").innerHTML = skeletonCards(4);
$("ticket-rows").innerHTML = skeletonRows(4);

async function load() {
  clearMessage("list-message");
  try {
    const [list, numbers] = await Promise.all([request("GET", TICKETS_API), overview(tickets !== null)]);
    tickets = list;
    renderSummary(numbers);
    renderList();
  } catch (err) {
    if (!tickets) $("summary").innerHTML = $("ticket-rows").innerHTML = "";
    showMessage("list-message", err.message, "error");
  }
}

function renderSummary(numbers) {
  const number = (statuses) => tickets.filter(t => statuses.includes(t.status)).length;
  $("summary").innerHTML = kpis([
    { image: "inbox", label: "Open tickets", value: tickets.length - number(FINISHED), note: "We are working on these" },
    { image: "chat", label: "Awaiting your reply", value: number(["Needs Information"]), note: "We need more information" },
    { image: "check", label: "Resolved", value: number(FINISHED), note: "Resolved or closed" },
    {
      image: "clock", label: "Avg. response time", value: hours(numbers.first_response_hours),
      note: numbers.answered_tickets ? "Until our first reply" : "No replies yet",
    },
  ]);
}

function renderList() {
  if (!tickets) return;
  const fits = (t, name) => !TABS[name] || TABS[name].includes(t.status);
  $("status-tabs").innerHTML = Object.keys(TABS).map(name => `
    <button type="button" data-tab="${name}" aria-pressed="${name === tab}">${name} <span>${tickets.filter(t => fits(t, name)).length}</span></button>`).join("");
  const words = $("list-search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const found = tickets.filter(t => fits(t, tab) &&
    words.every(word => `#${t.id} ${t.subject} ${t.description}`.toLowerCase().includes(word)));
  $("empty-note").hidden = tickets.length > 0;
  $("ticket-rows").innerHTML = found.sort((a, b) => b.id - a.id).map(t => `
    <tr class="clickable" data-id="${t.id}">
      <td class="main-cell"><a href="my-tickets.html?ticket=${t.id}">#${t.id} ${esc(t.subject)}</a></td>
      <td data-label="Status">${statusBadge(t.status)}</td>
      <td data-label="Created">${esc(dateTime(t.created_at))}</td>
      <td data-label="Last update"><span title="${esc(dateTime(t.updated_at))}">${esc(ago(t.updated_at))}</span></td>
    </tr>`).join("") || (tickets.length ? `
    <tr class="empty"><td colspan="4"><strong>No ticket fits.</strong><span>Try another filter or other words.</span></td></tr>` : "");
}

// Shows the ticket in the address, or the list if there is none.
function showView() {
  const wanted = ticketFromUrl();
  const ticket = tickets?.find(t => t.id === wanted);
  $("list-view").hidden = Boolean(ticket);
  $("details").hidden = !ticket;
  if (wanted && tickets && !ticket) {
    setTicketInUrl(null);
    showMessage("list-message", `You have no ticket #${wanted}.`, "error");
  }
  if (!ticket) return;
  $("details-title").textContent = ticket.subject;
  $("status-note").innerHTML = `<p>${statusBadge(ticket.status)} ${esc(STATUS_NOTES[ticket.status])}</p>`;
  $("status-note").classList.toggle("attention", ticket.status === "Needs Information");
  $("details-body").innerHTML = [
    ["Ticket", `#${ticket.id}`],
    ["Status", statusBadge(ticket.status)],
    ["Created", esc(dateTime(ticket.created_at))],
    ["Last update", esc(dateTime(ticket.updated_at))],
  ].map(([label, html]) => `<dt>${label}</dt><dd>${html}</dd>`).join("");
  showConversation(ticket);
}

function open(id) {
  setTicketInUrl(id, true);
  showView();
  scrollTo(0, 0);
}

$("ticket-rows").addEventListener("click", (e) => {
  const row = e.target.closest("tr[data-id]");
  if (!row || (e.target.closest("a") && (e.ctrlKey || e.metaKey || e.shiftKey))) return;
  e.preventDefault();
  open(Number(row.dataset.id));
});
$("back-link").addEventListener("click", async (e) => {
  if (e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  setTicketInUrl(null, true);
  showView();
  await load();
});
$("status-tabs").addEventListener("click", (e) => {
  const button = e.target.closest("[data-tab]");
  if (!button) return;
  tab = button.dataset.tab;
  renderList();
  $("status-tabs").querySelector(`[data-tab="${tab}"]`).focus();
});
$("list-search").addEventListener("input", renderList);
$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));
addEventListener("popstate", showView);

await load();
showView();
