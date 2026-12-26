import {
  $, AGENT_API, FINISHED, TICKETS_API, badge, clearMessage, dateTime, esc, hours, request, showMessage, statusBadge,
  tiles, whileBusy,
} from "../common.js";

const link = (t) => `<a href="index.html?ticket=${t.id}">#${t.id} ${esc(t.subject)}</a>`;
const rows = (tickets, columns, html, empty) =>
  tickets.map(html).join("") || `<tr><td colspan="${columns}" class="muted">${empty}</td></tr>`;

async function load() {
  clearMessage("page-message");
  try {
    const [stats, tickets] = await Promise.all([
      request("GET", `${AGENT_API}/dashboard`), request("GET", TICKETS_API),
    ]);
    render(stats, tickets);
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

function render(stats, tickets) {
  $("performance").innerHTML = tiles([
    ["Active tickets", stats.active],
    ["Waiting for acceptance", stats.waiting_acceptance],
    ["Resolved or closed", stats.finished],
    ["Finished in the last 7 days", stats.finished_last_7_days],
    ["Average time to finish", hours(stats.average_resolution_hours)],
    ["Messages sent", stats.replies_sent],
  ]);
  const active = tickets.filter(t => !FINISHED.includes(t.status));
  const finished = tickets.filter(t => FINISHED.includes(t.status)).reverse();

  $("waiting-rows").innerHTML = rows(active.filter(t => !t.accepted_at), 5, t => `
    <tr>
      <td>${link(t)}</td>
      <td>${esc(t.customer_name)}</td>
      <td>${statusBadge(t.status)}</td>
      <td>${esc(dateTime(t.assigned_at))}</td>
      <td><button type="button" class="small" data-accept="${t.id}">Accept</button></td>
    </tr>`, "Nothing is waiting.");
  $("active-rows").innerHTML = rows(active.filter(t => t.accepted_at), 5, t => `
    <tr>
      <td>${link(t)}</td>
      <td>${esc(t.customer_name)}</td>
      <td>${statusBadge(t.status)} ${t.escalated_at ? badge("Escalated", "warn") : ""}</td>
      <td>${esc(t.priority)}</td>
      <td>${esc(dateTime(t.updated_at))}</td>
    </tr>`, "You have no tickets in work.");
  $("finished-rows").innerHTML = rows(finished, 4, t => `
    <tr>
      <td>${link(t)}</td>
      <td>${esc(t.customer_name)}</td>
      <td>${statusBadge(t.status)}</td>
      <td>${esc(dateTime(t.resolved_at))}</td>
    </tr>`, "No finished tickets yet.");
}

$("waiting-rows").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-accept]");
  if (!button) return;
  whileBusy(button, async () => {
    try {
      await request("POST", `${AGENT_API}/tickets/${button.dataset.accept}/accept`);
      await load();
      showMessage("page-message", `Ticket #${button.dataset.accept} accepted.`, "ok");
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});
$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));

load();
