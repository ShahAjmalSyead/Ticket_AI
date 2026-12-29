// Helpers shared by every page: API calls, safe HTML, messages, and small components.
import { icon } from "./icons.js";

export const TICKETS_API = "/api/tickets";
export const DOCUMENTS_API = "/api/knowledge/documents";
export const SEARCH_API = "/api/knowledge/search";
export const CONFIGS_API = "/api/llm/configurations";
export const PROVIDERS_API = "/api/llm/providers";
export const PRICING_API = "/api/llm/pricing";
export const METRICS_API = "/api/llm/metrics";
export const TRACES_API = "/api/llm/traces";
export const PROMPTS_API = "/api/llm/prompts";
export const EVALUATIONS_API = "/api/evaluations";
export const ADMIN_API = "/api/admin";
export const AGENT_API = "/api/agent";

export const ROLE_NAMES = { customer: "User", support_agent: "Support agent", admin: "Admin" };
// No more work is expected on a ticket with one of these statuses.
export const FINISHED = ["Resolved", "Closed"];
export const STATUSES = ["Open", "In Progress", "Under Review", "Needs Information", ...FINISHED];
export const PRIORITIES = ["Critical", "High", "Medium", "Low"];  // set by the AI analysis, most urgent first

export const CATEGORIES = ["Technical", "Billing", "Account", "General"];
export const DOCUMENT_TYPES = ["FAQ", "Troubleshooting", "Policy", "Product Doc", "Resolved Ticket"];

// Labels and colours for the status of a grounded reply.
export const ASSIST_STATUS = {
  answered: ["Answered with sources", "good"],
  needs_review: ["Needs human review", "warn"],
  insufficient_evidence: ["Not in knowledge base", "bad"],
};

// Labels and colours for the status of an agent workflow run.
export const RUN_STATUS = {
  running: ["Running", ""],
  awaiting_approval: ["Waiting for your decision", "warn"],
  completed: ["Completed", "good"],
  rejected: ["Rejected", "bad"],
  escalated: ["Needs a person", "warn"],
  failed: ["Failed", "bad"],
  interrupted: ["Interrupted", "bad"],
};

// A trace can also belong to a ticket analysis, or to a request that failed.
export const TRACE_STATUS = {
  ok: ["Completed", "good"],
  ...ASSIST_STATUS,
  invalid_output: ["Unreadable AI answer", "bad"],
  error: ["Failed", "bad"],
};

export const $ = (id) => document.getElementById(id);

// Escape text before putting it into the page, so user input cannot run as HTML.
export function esc(value) {
  if (value === null || value === undefined || value === "") return "—";
  return String(value).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

export function showMessage(id, text, type) {
  $(id).textContent = text;
  $(id).className = "message " + type;
}

export function clearMessage(id) {
  showMessage(id, "", "");
}

// Turns the API error into readable text. FastAPI sends a list of problems for 422 errors.
function errorText(data, status) {
  if (Array.isArray(data.detail)) {
    return data.detail.map(d => `${d.loc ? d.loc[d.loc.length - 1] : "input"}: ${d.msg}`).join("; ");
  }
  return data.detail || `Request failed with status ${status}`;
}

// The signed-in user: { token, role, name }. Kept in this browser until sign-out or expiry,
// or only until the tab closes if the user did not choose "Remember me".
const SESSION_KEY = "support_session";

export function session() {
  try {
    return JSON.parse(sessionStorage.getItem(SESSION_KEY) || localStorage.getItem(SESSION_KEY)) || null;
  } catch {
    return null;
  }
}

export function saveSession(data, remember = true) {
  clearSession();
  (remember ? localStorage : sessionStorage).setItem(SESSION_KEY, JSON.stringify(data));
}

function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
  localStorage.removeItem(SESSION_KEY);
}

export function isStaff() {
  return session()?.role === "support_agent" || isAdmin();
}

export function isAdmin() {
  return session()?.role === "admin";
}

// The first page after sign-in. Each role has its own dashboard.
export function homePage(role) {
  return { admin: "admin.html", support_agent: "agent.html" }[role] || "my-tickets.html";
}

export function signOut() {
  clearSession();
  location.href = "login.html";
}

function withSignIn(headers) {
  const current = session();
  if (current) headers.Authorization = `Bearer ${current.token}`;
  return headers;
}

// A sign-in that has expired or was refused sends the user back to the sign-in page.
function endExpiredSession(res) {
  if (res.status !== 401) return;
  clearSession();
  if (!location.pathname.endsWith("login.html")) location.href = "login.html";
}

// Sends JSON, or multipart form data when the body is a FormData (file uploads).
export async function request(method, url, body) {
  const options = { method, headers: withSignIn({}) };
  if (body instanceof FormData) {
    options.body = body;
  } else if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const res = await fetch(url, options);
  endExpiredSession(res);
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(errorText(data, res.status));
  return data;
}

// Sends JSON and calls onEvent(name, data) for every server-sent event as it arrives.
export async function requestStream(url, body, onEvent) {
  const res = await fetch(url, {
    method: "POST",
    headers: withSignIn({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
  });
  endExpiredSession(res);
  if (!res.ok) throw new Error(errorText(await res.json().catch(() => ({})), res.status));
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();  // the last part may not be complete yet
    for (const block of blocks) {
      const [event, data] = block.split("\n").map(line => line.slice(line.indexOf(": ") + 2));
      onEvent(event, JSON.parse(data));
    }
  }
}

export function formData(form) {
  return Object.fromEntries(new FormData(form).entries());
}

// Disables a button while work runs, and restores it afterwards even if the work fails.
export async function whileBusy(button, work) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "Please wait...";
  try {
    return await work();
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

// Asks before something that costs money or cannot be undone. Resolves to true or false.
// The browser's own confirm() is not used: embedded browsers block it, and the button then seems dead.
export function ask(question, action, danger = false) {
  const dialog = document.createElement("dialog");
  dialog.innerHTML = `
    <form method="dialog">
      <p>${esc(question)}</p>
      <div class="actions">
        <button class="secondary" value="no">Cancel</button>
        <button class="${danger ? "danger" : ""}" value="yes">${esc(action)}</button>
      </div>
    </form>`;
  document.body.append(dialog);
  dialog.showModal();
  return new Promise(resolve => dialog.addEventListener("close", () => {
    dialog.remove();
    resolve(dialog.returnValue === "yes");  // the Escape key closes it without a value
  }));
}

export function fillSelect(select, values, anyLabel) {
  const any = anyLabel ? `<option value="">${esc(anyLabel)}</option>` : "";
  select.innerHTML = any + values.map(v => `<option>${esc(v)}</option>`).join("");
}

export function badge(text, tone = "") {
  return `<span class="badge ${tone}">${esc(text)}</span>`;
}

const STATUS_TONES = {
  "Open": "info", "In Progress": "progress", "Under Review": "review", "Needs Information": "warn",
  "Resolved": "good", "Closed": "",
};

export const statusBadge = (status) => badge(status, STATUS_TONES[status]);

const PRIORITY_TONES = { Critical: "bad", High: "warn", Medium: "info", Low: "" };

export function priorityBadge(priority) {
  return priority ? badge(priority, PRIORITY_TONES[priority]) : `<span class="muted">—</span>`;
}

// Gray placeholder rows for a table that is still loading.
export function skeletonRows(columns, rows = 4) {
  return `<tr class="loading">${`<td><span class="skeleton"></span></td>`.repeat(columns)}</tr>`.repeat(rows);
}

// Gray placeholder cards for numbers that are still loading.
export const skeletonCards = (cards) => `<div class="kpi"><span class="skeleton"></span><span class="skeleton"></span></div>`.repeat(cards);

// The large number cards on a dashboard. A card with `only` filters the ticket queue (see queue.js).
export function kpis(items) {
  return items.map(({ image, label, value, note, only }) => {
    const tag = only ? "button" : "div";
    return `
      <${tag} class="kpi" ${only ? `type="button" data-only="${esc(JSON.stringify(only))}"` : ""}>
        <span class="kpi-icon">${icon(image)}</span>
        <span class="kpi-label">${esc(label)}</span>
        <span class="kpi-value">${esc(value)}</span>
        <span class="kpi-note">${esc(note)}</span>
      </${tag}>`;
  }).join("");
}

// One bar per row. The number is always written out, so the bar length is never the only way to read it.
export function bars(items, empty = "No tickets yet.") {
  const largest = Math.max(1, ...items.map(i => i.count));
  return items.map(({ label, count }) => `
    <div class="chart-row" title="${esc(label)}: ${count}">
      <span>${esc(label)}</span>
      <div class="chart-track">${count ? `<div class="chart-bar" style="width:${(count / largest) * 100}%"></div>` : ""}</div>
      <strong>${count}</strong>
    </div>`).join("") || `<p class="muted">${esc(empty)}</p>`;
}

// First response time, tickets that need attention, and AI drafts. The page and its header share one request.
let overviewRequest = null;

export function overview(again = false) {
  if (again || !overviewRequest) {
    overviewRequest = request("GET", "/api/overview");
    if (again) document.dispatchEvent(new CustomEvent("overview", { detail: overviewRequest }));
  }
  return overviewRequest;
}

// Whether tickets can be assigned to this account.
export const canTakeTickets = (a) => a.role === "support_agent" && a.is_active && !a.is_service;

// Support agents who can be given a ticket. Admins only.
export async function loadAgents() {
  const agents = await request("GET", `${ADMIN_API}/users?role=support_agent`);
  return agents.filter(canTakeTickets);
}

export function agentOptions(agents, selectedId, emptyLabel) {
  return `<option value="">${esc(emptyLabel)}</option>` + agents.map(a =>
    `<option value="${a.id}" ${a.id === selectedId ? "selected" : ""}>${esc(a.full_name)}</option>`).join("");
}

// The choices for one ticket. An agent who was deactivated stays in the list, so it shows who has the ticket.
export function assigneeOptions(agents, t) {
  const known = !t.assigned_to_id || agents.some(a => a.id === t.assigned_to_id);
  const choices = known ? agents : [...agents, { id: t.assigned_to_id, full_name: `${t.assigned_to_name} (not active)` }];
  return agentOptions(choices, t.assigned_to_id, "Unassigned");
}

export function definitionList(fields) {
  return fields.map(([label, value]) => `<dt>${esc(label)}</dt><dd>${esc(value)}</dd>`).join("");
}

export function tiles(items) {
  return items.map(([label, value]) =>
    `<div class="tile"><div class="value">${esc(value)}</div><div class="label">${esc(label)}</div></div>`).join("");
}

export function percent(value) {
  return value === null || value === undefined ? null : `${Math.round(value * 100)}%`;
}

export const count = (value) => value.toLocaleString();
export const seconds = (ms) => ms === null ? null : `${(ms / 1000).toFixed(2)} s`;

// A length of time given in hours, in the unit that is easiest to read.
export function hours(value) {
  if (value === null || value === undefined) return null;
  if (value < 1) return Math.round(value * 60) ? `${Math.round(value * 60)} min` : "< 1 min";
  return value < 48 ? `${value.toFixed(1)} h` : `${(value / 24).toFixed(1)} days`;
}

export const NO_PRICE = "Pricing unavailable";

// Costs are often far below one cent, so small amounts get more digits. Without a price there is no amount.
export function cost(value) {
  if (value === null || value === undefined) return NO_PRICE;
  return `$${value.toFixed(value >= 1 ? 4 : value === 0 || value >= 0.000001 ? 6 : 10)}`;
}

// The price of a model from the list the API returns. One without a provider fits any provider.
export const findPrice = (prices, provider, model) =>
  prices.find(p => p.provider === provider && p.model === model) || prices.find(p => !p.provider && p.model === model);

export const priceText = (p) => `$${p.input_per_million} in / $${p.output_per_million} out per 1M tokens`;

export function traceLink(id) {
  return `<a href="traces.html?id=${Number(id)}">Trace #${Number(id)}</a>`;
}

export function yesNo(value) {
  return value === null || value === undefined ? null : (value ? "Yes" : "No");
}

export function dateTime(value) {
  return value ? new Date(value).toLocaleString() : null;
}

// How long ago something happened, for example "5 min ago". Show dateTime() too, as a title.
export function ago(value) {
  if (!value) return null;
  const minutes = Math.floor((Date.now() - new Date(value)) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 60 * 24) return `${Math.floor(minutes / 60)} h ago`;
  const days = Math.floor(minutes / (60 * 24));
  return days < 30 ? `${days} day${days === 1 ? "" : "s"} ago` : new Date(value).toLocaleDateString();
}

// The ticket chosen in the address, for example assist.html?ticket=3.
export function ticketFromUrl() {
  return Number(new URLSearchParams(location.search).get("ticket")) || null;
}

// With push, the browser's Back button returns to what was on screen before.
export function setTicketInUrl(id, push = false) {
  history[push ? "pushState" : "replaceState"](null, "", id ? `?ticket=${id}` : location.pathname);
}

// The words typed into the search box at the top of any page.
export const searchFromUrl = () => new URLSearchParams(location.search).get("q") || "";

// Fills a dropdown with tickets, starts on the one in the address, and calls
// onSelect(ticketId or null) at the start and on every change.
export async function ticketPicker(select, onSelect) {
  const tickets = await request("GET", TICKETS_API);
  select.innerHTML =
    `<option value="">${tickets.length ? "Choose a ticket" : "No tickets yet"}</option>` +
    tickets.map(t => `<option value="${t.id}">#${t.id} ${esc(t.subject)} (${esc(t.customer_name)})</option>`).join("");

  const wanted = ticketFromUrl();
  if (tickets.some(t => t.id === wanted)) select.value = String(wanted);
  else if (wanted) setTicketInUrl(null);

  const changed = () => {
    const id = Number(select.value) || null;
    setTicketInUrl(id);
    onSelect(id);
  };
  select.addEventListener("change", changed);
  changed();
}
