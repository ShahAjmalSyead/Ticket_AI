import {
  $, ADMIN_API, METRICS_API, RUN_STATUS, TICKETS_API, ago, badge, bars, canTakeTickets, clearMessage, cost, count,
  dateTime, esc, hours, kpis, overview, percent, request, seconds, session, showMessage, skeletonCards, tiles, whileBusy,
} from "../common.js";
import { connectCards, createQueue, triage } from "../queue.js";

let loaded = false;
const queue = createQueue($("queue"), { onChange: load });
connectCards($("kpis"), queue);
$("greeting").textContent = `Welcome back, ${session()?.name || "admin"}`;
$("kpis").innerHTML = skeletonCards(4);

async function load() {
  clearMessage("page-message");
  try {
    const [data, tickets, accounts, llm, numbers] = await Promise.all([
      request("GET", `${ADMIN_API}/dashboard`), request("GET", TICKETS_API), request("GET", `${ADMIN_API}/users`),
      request("GET", METRICS_API), overview(loaded),
    ]);
    loaded = true;
    renderCards(data, numbers);
    queue.show({ tickets, drafts: numbers.drafts, agents: accounts.filter(canTakeTickets) });
    $("triage").innerHTML = triage(tickets);
    render(data);
    renderWorkflows(data.workflows);
    renderUsage(llm);
    renderAccounts(accounts);
  } catch (err) {
    if (!loaded) $("kpis").innerHTML = "";
    queue.fail("");
    showMessage("page-message", err.message, "error");
  }
}

function renderCards(d, numbers) {
  $("kpis").innerHTML = kpis([
    { image: "inbox", label: "Open queue", value: d.active, note: `${d.escalated} escalated`, only: { status: "active" } },
    { image: "unassigned", label: "Unassigned tickets", value: d.unassigned, note: "Active, without an agent", only: { owner: "none" } },
    {
      image: "spark", label: "AI drafts ready", value: numbers.drafts.filter(x => x.has_text).length,
      note: "Waiting for a person to check", only: { ai: "draft" },
    },
    {
      image: "clock", label: "Avg. first response", value: hours(numbers.first_response_hours),
      note: `${numbers.answered_tickets} answered ticket${numbers.answered_tickets === 1 ? "" : "s"}`,
    },
  ]);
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
      <small title="${esc(dateTime(e.created_at))}">${e.actor_name ? `${esc(e.actor_name)} · ` : ""}${esc(ago(e.created_at))}</small></li>`).join("") ||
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

$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));

load();
