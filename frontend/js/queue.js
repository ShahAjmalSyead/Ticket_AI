// The ticket table of support staff, with filters. Used on the admin and agent dashboards and on the ticket list.
import {
  ADMIN_API, AGENT_API, FINISHED, PRIORITIES, STATUSES, ago, assigneeOptions, badge, bars, dateTime, esc, isAdmin,
  priorityBadge, request, skeletonRows, statusBadge, whileBusy,
} from "./common.js";

const PAGE_SIZE = 10;

const isActive = (t) => !FINISHED.includes(t.status);
const option = (value, label = value) => `<option value="${value === "" ? "" : esc(value)}">${esc(label)}</option>`;

// Escalated tickets first, then the most urgent, then the one that has waited longest. Finished ones come last.
const urgency = (t) => PRIORITIES.includes(t.priority) ? PRIORITIES.indexOf(t.priority) : PRIORITIES.length;
const byImportance = (a, b) =>
  isActive(b) - isActive(a) || Boolean(b.escalated_at) - Boolean(a.escalated_at) || urgency(a) - urgency(b) || a.id - b.id;

/**
 * status: which tickets to show first: "active", "all" or one status.
 * onOpen(id): opens a ticket on this page. Without it the links lead to the ticket page.
 * onChange(): called after a ticket was assigned or accepted, to load everything again.
 */
export function createQueue(host, { status = "active", query = "", onOpen = null, onChange }) {
  const admin = isAdmin();
  const columns = admin ? 6 : 5;
  let tickets = null;
  let drafts = new Map();  // ticket ID -> the AI draft waiting for review
  let agents = [];
  let shown = PAGE_SIZE;
  const selected = new Set();

  host.innerHTML = `
    <div class="filters">
      <input type="search" data-filter="query" aria-label="Search in this list" placeholder="Search in this list" />
      <select data-filter="status" aria-label="Status">
        ${option("active", "Active tickets")}${option("all", "All statuses")}${STATUSES.map(s => option(s)).join("")}
      </select>
      <select data-filter="priority" aria-label="Priority">
        ${option("", "Any priority")}${PRIORITIES.map(p => option(p)).join("")}${option("none", "No priority yet")}
      </select>
      <select data-filter="owner" aria-label="${admin ? "Assigned agent" : "Acceptance"}">
        ${admin ? "" : option("", "Accepted or not") + option("waiting", "Waiting for me to accept")}
      </select>
      <select data-filter="ai" aria-label="AI help">
        ${option("", "Any AI help")}${option("draft", "AI draft ready")}${option("analyzed", "Analyzed")}${option("none", "Not analyzed")}
      </select>
      <label class="check"><input type="checkbox" data-filter="escalated" /> Escalated only</label>
    </div>
    <div class="bulk" hidden>
      <strong data-count></strong>
      <select aria-label="Agent for the selected tickets" data-bulk-agent></select>
      <button type="button" class="small" data-bulk-assign>Assign</button>
      <button type="button" class="small secondary" data-bulk-clear>Clear selection</button>
    </div>
    <div class="message" role="status"></div>
    <div class="table-wrap">
      <table class="stack queue">
        <thead><tr>
          ${admin ? `<th class="pick"><input type="checkbox" data-pick-all aria-label="Select all tickets shown" /></th>` : ""}
          <th>Ticket</th><th>Status</th><th>Priority</th><th>AI help</th><th>${admin ? "Assigned to" : "Accepted"}</th>
        </tr></thead>
        <tbody>${skeletonRows(columns)}</tbody>
      </table>
    </div>
    <div class="queue-foot"><span class="muted" data-total></span><button type="button" class="secondary small" data-more hidden>Show more</button></div>`;

  const find = (selector) => host.querySelector(selector);
  const filter = (name) => find(`[data-filter="${name}"]`);
  const body = find("tbody");
  filter("status").value = status;
  filter("query").value = query;

  function say(text, tone = "") {
    find(".message").textContent = text;
    find(".message").className = `message ${tone}`;
  }

  function matches(t) {
    const wanted = filter("status").value;
    if (wanted === "active" ? !isActive(t) : wanted !== "all" && t.status !== wanted) return false;
    const priority = filter("priority").value;
    if (priority && (priority === "none" ? t.priority : t.priority !== priority)) return false;
    const owner = filter("owner").value;
    if (owner === "waiting" ? t.accepted_at || !isActive(t) : owner && String(t.assigned_to_id ?? "none") !== owner) return false;
    const ai = filter("ai").value;
    if (ai === "draft" && !drafts.get(t.id)?.has_text) return false;
    if (ai === "analyzed" && !t.category || ai === "none" && t.category) return false;
    if (filter("escalated").checked && !t.escalated_at) return false;
    const words = filter("query").value.toLowerCase().split(/\s+/).filter(Boolean);
    const text = `#${t.id} ${t.subject} ${t.customer_name} ${t.customer_email} ${t.category || ""} ${t.description}`.toLowerCase();
    return words.every(word => text.includes(word));
  }

  function aiHelp(t) {
    const draft = drafts.get(t.id);
    if (draft) {
      const confidence = draft.confidence ? `<small>${esc(draft.confidence)} confidence</small>` : "";
      return (draft.has_text ? badge("Draft ready", draft.status === "answered" ? "ai" : "warn") : badge("No answer", "bad")) + confidence;
    }
    return t.category ? badge("Analyzed", "ai") : `<span class="muted">Not analyzed</span>`;
  }

  function owner(t) {
    if (admin) {
      return `<select data-assign="${t.id}" aria-label="Agent for ticket ${t.id}">${assigneeOptions(agents, t)}</select>`;
    }
    if (t.accepted_at) return `<span title="${esc(dateTime(t.accepted_at))}">${esc(ago(t.accepted_at))}</span>`;
    return isActive(t) ? `<button type="button" class="small" data-accept="${t.id}">Accept</button>` : "—";
  }

  function row(t) {
    const pick = admin
      ? `<td class="pick"><input type="checkbox" data-pick="${t.id}" aria-label="Select ticket ${t.id}" ${selected.has(t.id) ? "checked" : ""} /></td>`
      : "";
    return `
      <tr class="clickable ${selected.has(t.id) ? "selected" : ""}" data-id="${t.id}">
        ${pick}
        <td class="main-cell">
          <a href="index.html?ticket=${t.id}" data-open="${t.id}">#${t.id} ${esc(t.subject)}</a>
          <small>${esc(t.customer_name)}${t.category ? ` · ${esc(t.category)}` : ""} · <span title="${esc(dateTime(t.updated_at))}">updated ${esc(ago(t.updated_at))}</span></small>
        </td>
        <td data-label="Status">${statusBadge(t.status)}${t.escalated_at ? ` ${badge("Escalated", "bad")}` : ""}</td>
        <td data-label="Priority">${priorityBadge(t.priority)}</td>
        <td data-label="AI help">${aiHelp(t)}</td>
        <td data-label="${admin ? "Assigned to" : "Accepted"}">${owner(t)}</td>
      </tr>`;
  }

  function render() {
    if (!tickets) return;
    const found = tickets.filter(matches).sort(byImportance);
    const visible = found.slice(0, shown);
    const seen = new Set(visible.map(t => t.id));
    for (const id of selected) if (!seen.has(id)) selected.delete(id);  // never change a ticket that is not on screen
    body.innerHTML = visible.map(row).join("") || `
      <tr class="empty"><td colspan="${columns}">
        <strong>${tickets.length ? "No ticket fits these filters." : "No tickets here yet."}</strong>
        <span>${tickets.length ? "Change the filters to see more tickets." : admin ? "New tickets appear here." : "An administrator assigns tickets to you."}</span>
      </td></tr>`;
    find("[data-total]").textContent = found.length ? `Showing ${visible.length} of ${found.length}` : "";
    find("[data-more]").hidden = found.length <= shown;
    renderSelection(visible.length);
  }

  function renderSelection(visible) {
    find(".bulk").hidden = !selected.size;
    find("[data-count]").textContent = `${selected.size} selected`;
    if (!admin) return;
    find("[data-pick-all]").checked = selected.size > 0 && selected.size === visible;
    find("[data-pick-all]").indeterminate = selected.size > 0 && selected.size < visible;
  }

  function refilter() {
    shown = PAGE_SIZE;
    say("");
    render();
  }

  // Assigns one ticket after the other. Says exactly how many worked if one of them fails.
  async function assign(ids, agentId, name) {
    let done = 0;
    let text;
    let tone = "ok";
    try {
      for (const id of ids) {
        await request("PUT", `${ADMIN_API}/tickets/${id}/assignment`, { agent_id: agentId });
        done += 1;
      }
      const what = ids.length === 1 ? `Ticket #${ids[0]}` : `${done} tickets`;
      text = agentId ? `${what} assigned to ${name}.` : `${what} now ${ids.length === 1 ? "has" : "have"} no agent.`;
    } catch (err) {
      text = ids.length === 1 ? err.message : `${done} of ${ids.length} tickets were changed. Then: ${err.message}`;
      tone = "error";
    }
    selected.clear();
    await onChange();
    say(text, tone);
  }

  host.addEventListener("input", (e) => { if (e.target.dataset.filter === "query") refilter(); });
  host.addEventListener("change", async (e) => {
    const { filter: name, assign: ticketId, pick } = e.target.dataset;
    if (name && name !== "query") refilter();
    if (pick) {
      selected[e.target.checked ? "add" : "delete"](Number(pick));
      render();
      find(`[data-pick="${pick}"]`).focus();
    }
    if ("pickAll" in e.target.dataset) {
      for (const box of body.querySelectorAll("[data-pick]")) {
        selected[e.target.checked ? "add" : "delete"](Number(box.dataset.pick));
      }
      render();
    }
    if (ticketId) {
      e.target.disabled = true;
      await assign([Number(ticketId)], Number(e.target.value) || null, e.target.selectedOptions[0].textContent);
    }
  });
  host.addEventListener("click", (e) => {
    const accept = e.target.closest("[data-accept]");
    if (accept) {
      whileBusy(accept, async () => {
        try {
          await request("POST", `${AGENT_API}/tickets/${accept.dataset.accept}/accept`);
          await onChange();
          say(`Ticket #${accept.dataset.accept} accepted.`, "ok");
        } catch (err) {
          say(err.message, "error");
        }
      });
      return;
    }
    if (e.target.closest("[data-more]")) {
      shown += PAGE_SIZE;
      render();
      return;
    }
    const link = e.target.closest("[data-open]");
    if (link) {
      if (!onOpen || e.ctrlKey || e.metaKey || e.shiftKey) return;  // the browser opens the link
      e.preventDefault();
      onOpen(Number(link.dataset.open));
      return;
    }
    // A click on an empty part of the row opens the ticket too.
    const line = e.target.closest("tr[data-id]");
    if (line && !e.target.closest("select, input, button, .pick")) line.querySelector("[data-open]").click();
  });
  find("[data-bulk-clear]").addEventListener("click", () => {
    selected.clear();
    render();
  });
  find("[data-bulk-assign]").addEventListener("click", (e) => {
    const choice = find("[data-bulk-agent]");
    if (choice.value) whileBusy(e.target, () => assign([...selected], Number(choice.value), choice.selectedOptions[0].textContent));
    else choice.focus();
  });

  return {
    show(data) {
      tickets = data.tickets;
      drafts = new Map(data.drafts.map(d => [d.ticket_id, d]));
      agents = data.agents || [];
      if (admin) {
        // Also list people who still have tickets but cannot get new ones.
        const names = new Map([...agents.map(a => [a.id, a.full_name]),
          ...tickets.filter(t => t.assigned_to_id).map(t => [t.assigned_to_id, t.assigned_to_name])]);
        const before = filter("owner").value;
        filter("owner").innerHTML = option("", "Any agent") + option("none", "Unassigned") +
          [...names].map(([id, name]) => option(id, name)).join("");
        filter("owner").value = names.has(Number(before)) ? before : before === "none" ? "none" : "";
        find("[data-bulk-agent]").innerHTML = option("", agents.length ? "Choose an agent" : "No active agents") +
          agents.map(a => option(a.id, a.full_name)).join("");
      }
      render();
    },
    // Shows exactly these tickets, for example { owner: "none" }. Used by the number cards.
    only(values) {
      const all = { query: "", status: "active", priority: "", owner: "", ai: "", ...values };
      for (const [name, value] of Object.entries(all)) filter(name).value = value;
      filter("escalated").checked = false;
      refilter();
      host.scrollIntoView({ block: "center" });
    },
    fail(text) {
      if (!tickets) body.innerHTML = "";
      say(text, "error");
    },
  };
}

// The number cards can filter the queue: a card with data-only='{"owner":"none"}' shows those tickets.
export function connectCards(cards, queue) {
  cards.addEventListener("click", (e) => {
    const card = e.target.closest("[data-only]");
    if (card) queue.only(JSON.parse(card.dataset.only));
  });
}

// How urgent the active tickets are and what they are about, from the AI analysis.
export function triage(tickets) {
  const active = tickets.filter(isActive);
  if (!active.length) return `<p class="muted">There are no active tickets.</p>`;
  const tally = (key, labels) => [...labels, null]
    .map(label => ({ label: label || "Not analyzed", count: active.filter(t => (t[key] || null) === label).length }));
  const categories = [...new Set(active.map(t => t.category).filter(Boolean))].sort();
  return `<h3>By priority</h3>${bars(tally("priority", PRIORITIES))}<h3>By category</h3>${bars(tally("category", categories))}`;
}
