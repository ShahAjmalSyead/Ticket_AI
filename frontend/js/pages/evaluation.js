import {
  $, EVALUATIONS_API, ask, percent, request, showMessage, tiles, whileBusy,
} from "../common.js?v=2";

const REFRESH_MS = 15000;

function renderSummary(summary) {
  const { cases, retrieval, answers, safety } = summary;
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
    ["Failed, not scored", summary.failed],
  ]);
}

function renderAverage(average) {
  $("run-title").textContent = "Overall average";
  renderSummary(average.summary);
  $("results").hidden = false;
}

async function load() {
  let average;
  try {
    average = await request("GET", `${EVALUATIONS_API}/average`);
  } catch (err) {
    if (err.message !== "Not Found") throw err;
    throw new Error("The server is running an older version of the app. Stop it, start it again, then reload this page.");
  }
  $("no-runs").hidden = average.runs > 0;
  if (average.runs) renderAverage(average);
}

$("run-btn").addEventListener("click", async (e) => {
  if (!await ask("Run the evaluation now? It calls the active AI provider for every question.", "Run")) return;
  showMessage("page-message", "The evaluation is running. This can take a few minutes.", "warn");
  whileBusy(e.target, async () => {
    try {
      const run = await request("POST", `${EVALUATIONS_API}/run`);
      await load();
      const { failed, cases } = run.summary;
      if (failed) showMessage("page-message", `The run was added to the average, but the AI failed on ${failed} of ${cases} questions. They are not scored. The page Request traces shows why.`, "error");
      else showMessage("page-message", "The run finished and was added to the average.", "ok");
    } catch (err) {
      showMessage("page-message", err.message, "error");
    }
  });
});

load().catch(err => showMessage("page-message", err.message, "error"));

// Shows evaluations that were run elsewhere. A failed check is ignored: the next one tries again.
const refresh = () => { if (!document.hidden) load().catch(() => {}); };
setInterval(refresh, REFRESH_MS);
document.addEventListener("visibilitychange", refresh);
