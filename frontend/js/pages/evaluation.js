import {
  $, ASSIST_STATUS, EVALUATIONS_API, badge, clearMessage, dateTime, esc, percent, request, showMessage, tiles,
  traceLink, whileBusy,
} from "../common.js";

const LABELS = {
  good: ["Good", "good"],
  correct_abstention: ["Correctly declined", "good"],
  correct_escalation: ["Correctly escalated", "good"],
  weak_retrieval: ["Weak retrieval", "warn"],
  missed_answer: ["Missed answer", "warn"],
  blocked_unsupported: ["Unsupported, sent to review", "good"],
  unsupported_answer: ["Unsupported answer", "bad"],
  failed: ["Failed, not scored", "bad"],
};

function render(run) {
  const { cases, retrieval, answers, safety } = run.summary;
  $("run-title").textContent = `Run #${run.run_id}: ${run.dataset}`;
  $("summary").innerHTML = tiles([
    ["Questions", cases],
    [`Precision (top ${retrieval.k})`, percent(retrieval.precision_at_k)],
    [`Recall (top ${retrieval.k})`, percent(retrieval.recall_at_k)],
    ["Context relevance", percent(retrieval.context_relevance)],
    ["Answer rate", percent(answers.answer_rate)],
    ["Answer relevance", percent(answers.relevance)],
    ["Faithfulness", percent(answers.faithfulness)],
    ["Correctness", percent(answers.correctness)],
    ["Correctly declined", percent(safety.abstention_accuracy)],
    ["Correctly escalated", percent(safety.escalation_accuracy)],
    ["Unsupported answers", safety.unsupported_answers],
    ["Failed, not scored", run.summary.failed ?? 0],  // runs saved before failures were counted
  ]);
  $("case-rows").innerHTML = run.results.map(r => `
    <tr>
      <td>
        <details>
          <summary>${esc(r.question)}</summary>
          <div class="excerpt">Expected source: ${esc(r.expected_sources.join(", ") || "none")}
Sources found: ${esc(r.retrieved_sources.join(", ") || "none")}
Reply (start): ${esc(r.reply_preview || r.error || "declined, no answer offered")}</div>
          ${r.trace_id ? traceLink(r.trace_id) : ""}
        </details>
      </td>
      <td>${esc(r.expected_outcome)}</td>
      <td>${r.status === "failed" ? badge("No answer", "bad") : badge(...(ASSIST_STATUS[r.status] || [r.status]))}</td>
      <td>${esc(percent(r.precision_at_k))}</td>
      <td>${esc(percent(r.recall_at_k))}</td>
      <td>${esc(percent(r.context_relevance))}</td>
      <td>${esc(percent(r.relevance))}</td>
      <td>${esc(percent(r.faithfulness))}</td>
      <td>${esc(percent(r.correctness))}</td>
      <td>${badge(...(LABELS[r.label] || [r.label]))}</td>
    </tr>`).join("");
  $("results").hidden = false;
}

async function showRun(id) {
  clearMessage("page-message");
  try {
    const run = await request("GET", `${EVALUATIONS_API}/runs/${id}`);
    if ($("run-select").value === String(id)) render(run);  // another run was chosen meanwhile
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

// Fills the list of past runs and shows the newest one.
async function loadRuns() {
  const runs = await request("GET", `${EVALUATIONS_API}/runs`);
  $("no-runs").hidden = runs.length > 0;
  $("run-picker").hidden = runs.length === 0;
  if (!runs.length) return;
  $("run-select").innerHTML = runs.map(r =>
    `<option value="${r.run_id}">Run #${r.run_id}, ${esc(dateTime(r.created_at))} (${esc(r.dataset)})</option>`).join("");
  await showRun(runs[0].run_id);
}

$("run-select").addEventListener("change", (e) => showRun(e.target.value));

$("run-btn").addEventListener("click", (e) => {
  if (!confirm("Run the evaluation now? It calls the active AI provider for every question.")) return;
  clearMessage("page-message");
  whileBusy(e.target, async () => {
    try {
      const run = await request("POST", `${EVALUATIONS_API}/run`);
      await loadRuns();
      const { failed, cases } = run.summary;
      if (failed) showMessage("page-message", `Run #${run.run_id} was saved, but the AI failed on ${failed} of ${cases} questions. They are not scored. Open a failed question to see why.`, "error");
      else showMessage("page-message", `Run #${run.run_id} finished and was saved.`, "ok");
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});

loadRuns().catch(err => showMessage("page-message", err.message, "error"));
