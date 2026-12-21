import {
  $, ASSIST_STATUS, EVALUATION_API, badge, clearMessage, esc, percent, request, showMessage, tiles, whileBusy,
} from "../common.js";

const LABELS = {
  good: ["Good", "good"],
  correct_abstention: ["Correctly declined", "good"],
  correct_escalation: ["Correctly escalated", "good"],
  weak_retrieval: ["Weak retrieval", "warn"],
  missed_answer: ["Missed answer", "warn"],
  unsupported_answer: ["Unsupported answer", "bad"],
};
// There is no API to read past runs, so the last result is kept for this browser tab.
const LAST_RUN = "last-evaluation-run";

function render(run) {
  const { cases, retrieval, answers, safety } = run.summary;
  $("run-title").textContent = `Run #${run.run_id}: ${run.dataset}`;
  $("summary").innerHTML = tiles([
    ["Questions", cases],
    [`Precision (top ${retrieval.k})`, percent(retrieval.precision_at_k)],
    [`Recall (top ${retrieval.k})`, percent(retrieval.recall_at_k)],
    ["Answer rate", percent(answers.answer_rate)],
    ["Relevance", percent(answers.relevance)],
    ["Faithfulness", percent(answers.faithfulness)],
    ["Correctness", percent(answers.correctness)],
    ["Correctly declined", percent(safety.abstention_accuracy)],
    ["Correctly escalated", percent(safety.escalation_accuracy)],
    ["Unsupported answers", safety.unsupported_answers],
  ]);
  $("case-rows").innerHTML = run.results.map(r => `
    <tr>
      <td>${esc(r.question)}</td>
      <td>${esc(r.expected_outcome)}</td>
      <td>${badge(...(ASSIST_STATUS[r.status] || [r.status]))}</td>
      <td>${esc(percent(r.precision_at_k))}</td>
      <td>${esc(percent(r.recall_at_k))}</td>
      <td>${esc(percent(r.faithfulness))}</td>
      <td>${esc(percent(r.correctness))}</td>
      <td>${badge(...(LABELS[r.label] || [r.label]))}</td>
    </tr>`).join("");
  $("results").hidden = false;
}

$("run-btn").addEventListener("click", (e) => {
  if (!confirm("Run the evaluation now? It calls the active AI provider for every question.")) return;
  clearMessage("page-message");
  whileBusy(e.target, async () => {
    try {
      const run = await request("POST", EVALUATION_API);
      sessionStorage.setItem(LAST_RUN, JSON.stringify(run));
      render(run);
      showMessage("page-message", `Run #${run.run_id} finished and was saved.`, "ok");
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});

const last = sessionStorage.getItem(LAST_RUN);
if (last) render(JSON.parse(last));
