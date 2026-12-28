import {
  $, ADMIN_API, FINISHED, METRICS_API, RUN_STATUS, TICKETS_API, agentOptions, badge, canTakeTickets, clearMessage, cost,
  count, dateTime, esc, hours, percent, request, seconds, showMessage, statusBadge, tiles, whileBusy,
} from "../common.js";

async function load() {
  clearMessage("page-message");
  try {
    const [data, tickets, accounts, llm] = await Promise.all([
      request("GET", `${ADMIN_API}/dashboard`), request("GET", TICKETS_API), request("GET", `${ADMIN_API}/users`),
      request("GET", METRICS_API),
    ]);
    render(data);
    renderWorkflows(data.workflows);
    renderUsage(llm);
    renderAccounts(accounts);
    const agents = accounts.filter(canTakeTickets);
    renderUnassigned(tickets.filter(t => !t.assigned_to_id && !FINISHED.includes(t.status)), agents);
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

// One bar per row. The number is always written out, so the bar length is never the only way to read it.
function bars(items, empty = "No tickets yet.") {
  const largest = Math.max(1, ...items.map(i => i.count));
  return items.map(({ label, count }) => `
    <div class="chart-row" title="${esc(label)}: ${count}">
      <span>${esc(label)}</span>
      <div class="chart-track">${count ? `<div class="chart-bar" style="width:${(count / largest) * 100}%"></div>` : ""}</div>
      <strong>${count}</strong>
    </div>`).join("") || `<p class="muted">${esc(empty)}</p>`;
}

function dayChart(days) {
  const largest = Math.max(1, ...days.map(d => d.count));
  return days.map(({ day, count }) => {
    const label = new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
    return `
      <div class="day" title="${esc(label)}: ${count}">
        <span class="day-count">${count || ""}</span>
        <div class="day-bar" style="height:${count ? Math.max(4, (count / largest) * 100) : 1}px"></div>
        <span class="day-label">${esc(label)}</span>
      </div>`;
  }).join("");
}

function render(d) {
  $("totals").innerHTML = tiles([
    ["All tickets", d.total],
    ["Active", d.active],
    ["Active and unassigned", d.unassigned],
    ["Escalated", d.escalated],
    ["Average time to finish", hours(d.average_resolution_hours)],
    ["Customers", d.customers],
  ]);
  $("by-status").innerHTML = bars(d.by_status);
  $("by-priority").innerHTML = bars(d.by_priority);
  $("by-category").innerHTML = bars(d.by_category);
  $("per-day").innerHTML = dayChart(d.created_per_day);
  $("agent-rows").innerHTML = d.agents.map(a => `
    <tr>
      <td>${esc(a.full_name)} ${a.is_active ? "" : badge("Inactive", "bad")}</td>
      <td>${a.active}</td>
      <td>${a.waiting_acceptance}</td>
      <td>${a.finished}</td>
      <td>${a.finished_last_7_days}</td>
      <td>${esc(hours(a.average_resolution_hours))}</td>
      <td>${a.replies_sent}</td>
    </tr>`).join("") ||
    `<tr><td colspan="7" class="muted">No support agents.</td></tr>`;
  $("activity").innerHTML = d.recent_activity.map(e => `
    <li><a href="index.html?ticket=${e.ticket_id}">Ticket #${e.ticket_id}</a>: ${esc(e.detail)}
      <span class="muted">${e.actor_name ? `by ${esc(e.actor_name)}` : ""} · ${esc(dateTime(e.created_at))}</span></li>`).join("") ||
    `<li class="muted">No activity recorded yet.</li>`;
}

function renderWorkflows(w) {
  $("workflow-totals").innerHTML = tiles([
    ["All runs", w.total],
    ["Waiting for a decision", w.waiting],
    ["Plans approved", w.approved],
    ["Plans rejected", w.rejected],
    ["Changes requested", w.changes_requested],
    ["Average time to finish", hours(w.average_hours)],
    ["Tool calls", w.tool_calls],
    ["Tool calls that worked", percent(w.tool_success_rate)],
  ]);
  $("workflow-status").innerHTML = bars(
    w.by_status.map(s => ({ label: RUN_STATUS[s.label]?.[0] || s.label, count: s.count })), "No runs yet.");
}

function renderUsage(m) {
  $("llm-totals").innerHTML = tiles([
    ["AI requests", count(m.requests)],
    ["Failed requests", percent(m.error_rate)],
    ["Average time", seconds(m.average_latency_ms)],
    ["Slowest 5% take over", seconds(m.p95_latency_ms)],
    ["Tokens in", count(m.input_tokens)],
    ["Tokens out", count(m.output_tokens)],
    ["Estimated cost", m.requests ? cost(m.estimated_cost) : null],
  ]);
}

function renderAccounts(accounts) {
  const count = (role, active) => accounts.filter(a => a.role === role && a.is_active === active).length;
  $("account-totals").innerHTML = tiles([
    ["Active admins", count("admin", true)],
    ["Inactive admins", count("admin", false)],
    ["Active users", count("customer", true)],
    ["Inactive users", count("customer", false)],
  ]);
}

function renderUnassigned(tickets, agents) {
  $("unassigned-rows").innerHTML = tickets.map(t => `
    <tr>
      <td><a href="index.html?ticket=${t.id}">#${t.id} ${esc(t.subject)}</a></td>
      <td>${esc(t.customer_name)}</td>
      <td>${statusBadge(t.status)} ${t.escalated_at ? badge("Escalated", "warn") : ""}</td>
      <td>${esc(dateTime(t.created_at))}</td>
      <td><select data-ticket="${t.id}" aria-label="Assign ticket ${t.id}" ${agents.length ? "" : "disabled"}>
        ${agentOptions(agents, null, agents.length ? "Choose an agent" : "No active agents")}
      </select></td>
    </tr>`).join("") || `<tr><td colspan="5" class="muted">Every active ticket has an agent.</td></tr>`;
}

$("unassigned-rows").addEventListener("change", async (e) => {
  const select = e.target;
  const agent = select.selectedOptions[0].textContent;
  if (!select.value) return;
  select.disabled = true;
  try {
    await request("PUT", `${ADMIN_API}/tickets/${select.dataset.ticket}/assignment`, { agent_id: Number(select.value) });
    await load();
    showMessage("page-message", `Ticket #${select.dataset.ticket} assigned to ${agent}.`, "ok");
  } catch (err) {
    select.disabled = false;
    select.value = "";
    showMessage("page-message", err.message, "error");
  }
});
$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));

load();
