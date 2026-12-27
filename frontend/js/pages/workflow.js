import {
  $, TICKETS_API, badge, clearMessage, dateTime, definitionList, esc, hours, percent, request, requestStream,
  seconds, showMessage, ticketPicker, whileBusy, yesNo,
} from "../common.js";

const WORKFLOWS_API = "/api/workflows";

const RUN_STATUS = {
  running: ["Running", ""],
  awaiting_approval: ["Waiting for your decision", "warn"],
  completed: ["Completed", "good"],
  rejected: ["Rejected", "bad"],
  escalated: ["Needs a person", "warn"],
  failed: ["Failed", "bad"],
  interrupted: ["Interrupted", "bad"],
};
const ACTIONS = { add_internal_note: "Add internal note", set_status: "Change ticket status" };
const DECISIONS = {
  approve: ["Approved", "good"],
  reject: ["Rejected", "bad"],
  request_changes: ["Changes requested", "warn"],
};
const TOOL_RESULTS = { applied: ["Done", "good"], retrying: ["Failed, tried again", "warn"] };
const AGENTS = {
  supervisor: "Supervisor", research: "Research agent", analysis: "Analysis agent",
  execution: "Execution agent", reviewer: "Reviewer", apply: "MCP tools", system: "System",
};

let ticketId = null;
let run = null;  // the run on screen

const runBadge = (status) => badge(...(RUN_STATUS[status] || [status, ""]));
const logLine = (e) => `
  <li><strong>${esc(AGENTS[e.agent] || e.agent)}</strong>: ${esc(e.event.replaceAll("_", " "))}
    <span class="muted">${esc(e.detail)} · ${esc(dateTime(e.at))}${e.duration_ms === undefined ? "" : ` · ${esc(seconds(e.duration_ms))}`}</span></li>`;

async function selectTicket(id) {
  ticketId = id;
  run = null;
  clearMessage("page-message");
  $("start-btn").disabled = !id;
  // Never leave another ticket's plan on screen, where it could be approved by mistake.
  $("ticket-description").hidden = $("ticket-link").hidden = $("live-section").hidden = true;
  $("runs-section").hidden = $("run").hidden = true;
  if (!id) return;
  try {
    const [ticket] = await Promise.all([request("GET", `${TICKETS_API}/${id}`), loadRuns(id, true)]);
    if (ticketId !== id) return;
    $("ticket-description").textContent = ticket.description;
    $("ticket-link").href = `index.html?ticket=${id}`;
    $("ticket-description").hidden = $("ticket-link").hidden = false;
  } catch (err) {
    if (ticketId === id) showMessage("page-message", err.message, "error");
  }
}

async function loadRuns(id, openLatest = false) {
  const { runs } = await request("GET", `${TICKETS_API}/${id}/history`);
  if (ticketId !== id) return;
  $("runs-section").hidden = runs.length === 0;
  $("runs").innerHTML = [...runs].reverse().map(r => `
    <div class="item">
      <button type="button" class="link" data-run="${esc(r.run_id)}">${esc(dateTime(r.started_at))}</button>
      ${runBadge(r.status)}
      ${r.stop_reason ? `<div class="muted">${esc(r.stop_reason)}</div>` : ""}
    </div>`).join("");
  if (openLatest && runs.length) await openRun(runs.at(-1).run_id);
}

async function openRun(runId) {
  const id = ticketId;
  const opened = await request("GET", `${WORKFLOWS_API}/${runId}`);
  if (ticketId === id) render(opened);
}

// ---- One run ----

function render(r) {
  run = r;
  $("run").innerHTML = [
    summaryHtml(r), planHtml(r), analysisHtml(r), sourcesHtml(r), approvalsHtml(r), toolCallsHtml(r), logHtml(r),
  ].join("");
  $("run").hidden = false;
}

const OUTCOMES = { done: "done", failed: "failed", not_attempted: "not tried" };

function duration(from, to) {
  if (!from || !to) return null;
  const ms = new Date(to) - new Date(from);
  return ms < 60000 ? seconds(ms) : hours(ms / 3600000);
}

const planSteps = (steps) => steps.map((s, i) => `${i + 1}. ${s.step}: ${s.done ? "done" : "not done"}`).join("\n");

function summaryHtml(r) {
  const report = r.report;
  return `
    <section>
      <h2>${report ? "Final report" : "Current run"} ${runBadge(r.status)}</h2>
      <dl class="report">${definitionList(report ? [
        ["Ticket", report.ticket.subject],
        ["Category and priority", [report.ticket.category, report.ticket.priority].filter(Boolean).join(", ")],
        ["Ticket summary", report.ticket.summary],
        ["Started", dateTime(report.started_at)],
        ["Finished", dateTime(report.finished_at)],
        ["Total time, with waiting", duration(report.started_at, report.finished_at)],
        ["Outcome", report.reason],
        ["Task plan", planSteps(report.task_plan)],
        ["Research sources", report.sources.map(s => `${s.title} (${s.filename})${s.used ? ", used in the answer" : ""}`).join("\n")],
        ["Likely cause", report.likely_cause],
        ["Recommended resolution", report.recommended_resolution],
        ["Confidence", percent(report.confidence)],
        ["Actions", report.actions.map(a =>
          `${ACTIONS[a.action] || a.action}: ${a.value} (${OUTCOMES[a.outcome]}${a.attempts > 1 ? `, ${a.attempts} tries` : ""})`).join("\n")],
        ["Decisions", report.approvals.map(a =>
          `${DECISIONS[a.decision]?.[0] || a.decision}${a.reviewer_name ? ` by ${a.reviewer_name}` : ""}, ${dateTime(a.at)}`).join("\n")],
        ["Failed tries", report.failed_tries],
      ] : [
        ["Started", dateTime(r.started_at)],
        ["Current step", AGENTS[r.current_step]],
        ["Plan version", r.plan_version],
        ["Task plan", planSteps(r.task_plan)],
      ])}</dl>
      ${r.status === "running" ? `<p class="muted">The agents are working on this run. If the server was stopped,
        you can continue the run after ${esc(dateTime(r.busy_until))}.</p>` : ""}
      ${r.can_continue ? `
        <p>${r.status === "interrupted" ? "This run was cut short." : "This problem may have passed."}
          You can continue from the last saved step. Changes that were already made are not made again.</p>
        <div class="actions"><button type="button" id="continue-btn">Continue run</button></div>` : ""}
    </section>`;
}

function planHtml(r) {
  if (!r.proposed_actions.length) return "";
  const waiting = r.status === "awaiting_approval";
  return `
    <section>
      <h2>Proposed plan</h2>
      ${r.proposed_actions.map(a => `
        <div class="citation"><strong>${esc(ACTIONS[a.action] || a.action)}</strong>
          <div class="reply">${esc(a.value)}</div>
          <div class="muted">${esc(a.reason)}</div>
        </div>`).join("")}
      ${waiting ? `
        <form id="decision-form">
          <label>Note (needed when you request changes)
            <textarea name="note" maxlength="1000" placeholder="For example: also ask the customer for the order number"></textarea>
          </label>
          <div class="actions">
            <button type="submit" value="approve">Approve and apply</button>
            <button type="submit" value="request_changes" class="secondary">Request changes</button>
            <button type="submit" value="reject" class="danger">Reject</button>
          </div>
        </form>` : ""}
    </section>`;
}

function analysisHtml(r) {
  const a = r.analysis;
  if (!a) return "";
  return `
    <section>
      <h2>Agent analysis</h2>
      <dl>${definitionList([
        ["Likely cause", a.likely_cause],
        ["Recommended resolution", a.recommended_resolution],
        ["Confidence", percent(a.confidence)],
        ["Needs more information", yesNo(a.needs_customer_info)],
        ["Should go to a person", yesNo(a.escalate)],
        ["Uncertainty", a.uncertainty],
      ])}</dl>
    </section>`;
}

function sourcesHtml(r) {
  const used = r.analysis?.sources_used || [];
  return `
    <section>
      <h2>Sources found</h2>
      ${r.sources.map(s => `
        <div class="citation"><strong>${esc(s.title)}</strong> ${used.includes(s.chunk_id) ? badge("Used in the answer", "good") : ""}
          <div class="muted">${esc(s.filename)} · match ${s.score.toFixed(2)}</div>
        </div>`).join("") || `<p class="muted">No knowledge base passage matched this ticket.</p>`}
    </section>`;
}

function approvalsHtml(r) {
  if (!r.approvals.length) return "";
  return `
    <section>
      <h2>Approval history</h2>
      ${r.approvals.map(a => `
        <div class="item">${badge(...(DECISIONS[a.decision] || [a.decision, ""]))}
          ${a.reviewer_name ? `by ${esc(a.reviewer_name)}` : ""}
          <span class="muted">${a.plan_version ? `plan version ${esc(a.plan_version)} · ` : ""}${esc(dateTime(a.at))}</span>
          ${a.note ? `<div class="reply">${esc(a.note)}</div>` : ""}
        </div>`).join("")}
    </section>`;
}

function toolCallsHtml(r) {
  const calls = r.events.filter(e => e.agent === "apply");
  if (!calls.length) return "";
  return `
    <section>
      <h2>Tool calls</h2>
      ${calls.map(e => `
        <div class="item">${badge(...(TOOL_RESULTS[e.event] || ["Failed", "bad"]))}
          ${esc(e.detail)} <span class="muted">${esc(dateTime(e.at))}${e.duration_ms === undefined ? "" : ` · ${esc(seconds(e.duration_ms))}`}</span></div>`).join("")}
    </section>`;
}

function logHtml(r) {
  return `
    <section>
      <h2>Execution log</h2>
      <p class="muted">Shows the steps only. Prompts, keys and customer details are never logged here.</p>
      <ul class="timeline">${r.events.map(logLine).join("")}</ul>
    </section>`;
}

// ---- Buttons ----

$("start-btn").addEventListener("click", async (e) => {
  const id = ticketId;
  clearMessage("page-message");
  $("run").hidden = true;
  $("live-log").innerHTML = "";
  $("live-status").textContent = "The agents are working...";
  $("live-section").hidden = false;
  $("ticket-select").disabled = true;  // the ticket cannot be changed while the agents work on it
  await whileBusy(e.target, async () => {
    let finished = null;
    try {
      await requestStream(`${WORKFLOWS_API}/tickets/${id}/stream`, {}, (event, data) => {
        if (event === "log") $("live-log").insertAdjacentHTML("beforeend", logLine(data));
        else if (event === "done") finished = data;
        else if (event === "error") throw new Error(data.detail);
      });
      if (!finished) throw new Error("The connection ended before the run was finished. Please try again.");
      render(finished);
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
    $("live-section").hidden = true;  // the finished run shows the same log
    await loadRuns(id).catch(err => showMessage("page-message", err.message, "error"));
  });
  $("ticket-select").disabled = false;
});

$("runs").addEventListener("click", (e) => {
  const runId = e.target.closest("button[data-run]")?.dataset.run;
  if (!runId) return;
  clearMessage("page-message");
  openRun(runId).then(() => $("run").scrollIntoView({ block: "start" }))
    .catch(err => showMessage("page-message", err.message, "error"));
});

function showResult(text, tone) {
  showMessage("page-message", text, tone);
  $("page-message").scrollIntoView({ block: "center" });
}

// Shows a run after a decision, or after it was continued.
async function showChangedRun(changed) {
  render(changed);
  const [text, tone] = {
    completed: ["Approved. The changes were made on the ticket.", "ok"],
    rejected: ["Rejected. Nothing was changed.", "ok"],
    awaiting_approval: ["The plan is ready. Please review it.", "ok"],
    interrupted: ["The run was cut short. You can continue it below.", "error"],
  }[changed.status] || [changed.stop_reason, "warn"];
  showResult(text, tone);
  await loadRuns(ticketId);
}

$("run").addEventListener("click", (e) => {
  if (e.target.id !== "continue-btn") return;
  const id = ticketId;
  clearMessage("page-message");
  whileBusy(e.target, async () => {
    try {
      const continued = await request("POST", `${WORKFLOWS_API}/${run.run_id}/continue`);
      if (ticketId === id) await showChangedRun(continued);
    } catch (err) {
      if (ticketId === id) showResult(err.message, "error");
    }
  });
});

$("run").addEventListener("submit", (e) => {
  e.preventDefault();
  const { run_id, plan_version } = run;
  const id = ticketId;
  const decision = e.submitter.value;
  const note = e.target.elements.note.value.trim();
  clearMessage("page-message");
  if (decision === "request_changes" && !note) {
    showResult("Write in the note what should change.", "error");
    return;
  }
  const buttons = e.target.querySelectorAll("button");
  whileBusy(e.submitter, async () => {
    buttons.forEach(b => { b.disabled = true; });
    try {
      const decided = await request("POST", `${WORKFLOWS_API}/${run_id}/decision`, { decision, note: note || null, plan_version });
      if (ticketId === id) await showChangedRun(decided);
    } catch (err) {
      if (ticketId === id) showResult(err.message, "error");
    } finally {
      buttons.forEach(b => { b.disabled = false; });
    }
  });
});

ticketPicker($("ticket-select"), selectTicket)
  .catch(err => showMessage("page-message", err.message, "error"));
