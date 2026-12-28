import {
  $, PROMPTS_API, TRACES_API, TRACE_STATUS, badge, clearMessage, cost, count, dateTime, definitionList, esc,
  formData, percent, priceText, request, seconds, showMessage, tiles, whileBusy,
} from "../common.js";

const PAGE_SIZE = 50;
const OPERATIONS = { analyze: "Ticket analysis", assist: "Grounded reply", chat: "Support chat", workflow: "Agent workflow", evaluation: "Evaluation", connection_test: "Connection test" };
const STEPS = { retrieval: "Retrieval", rerank: "Reranking", generation: "AI answer", tool: "Tool call" };
const SCORES = {
  context_relevance: "Context relevance", relevance: "Answer relevance", faithfulness: "Faithfulness", correctness: "Correctness",
  precision_at_k: "Search precision", recall_at_k: "Search recall",
};

let traces = [];
let selectedId = null;

const statusBadge = (status) => badge(...(TRACE_STATUS[status] || [status]));
const modelName = (item) => [item.provider, item.model].filter(Boolean).join(" / ");
// null means the provider did not report the number. That is not the same as 0.
const number = (value) => value === null || value === undefined ? null : count(value);
// "Pricing unavailable" is only for a call that used tokens. A failed request can have used none.
const costOf = (item, name = "estimated_cost") => item.input_tokens === null || item.input_tokens === undefined ? null : cost(item[name]);
// Requests recorded before the split was added have a total only.
const splitOf = (t, name) => t[name] === null && t.estimated_cost !== null ? "Not recorded" : costOf(t, name);

// ---- List ----

async function load(more = false) {
  clearMessage("page-message");
  const query = new URLSearchParams({ limit: PAGE_SIZE, offset: more ? traces.length : 0 });
  for (const [name, value] of Object.entries(formData($("filter-form")))) if (value) query.set(name, value);
  try {
    const page = await request("GET", `${TRACES_API}?${query}`);
    // A request made meanwhile shifts the pages, so skip rows that are already shown.
    traces = more ? [...traces, ...page.filter(t => !traces.some(old => old.id === t.id))] : page;
    $("more-btn").hidden = page.length < PAGE_SIZE;
    renderRows();
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

function renderRows() {
  $("trace-rows").innerHTML = traces.map(t => `
    <tr class="${t.id === selectedId ? "selected" : ""}">
      <td><button type="button" class="link" data-id="${t.id}">#${t.id}</button></td>
      <td>${esc(dateTime(t.created_at))}</td>
      <td>${esc(OPERATIONS[t.operation] || t.operation)}</td>
      <td>${t.ticket_id ? `#${t.ticket_id}` : "—"}</td>
      <td>${esc(modelName(t))}</td>
      <td>${esc(t.prompt_version)}</td>
      <td>${esc(seconds(t.latency_ms))}</td>
      <td>${esc(number(t.input_tokens))} / ${esc(number(t.output_tokens))}${t.usage_estimated ? " (estimated)" : ""}</td>
      <td>${esc(costOf(t))}</td>
      <td>${statusBadge(t.status)}</td>
    </tr>`).join("") || `<tr><td colspan="10" class="muted">No AI requests found.</td></tr>`;
}

$("trace-rows").addEventListener("click", (e) => {
  const id = Number(e.target.closest("button[data-id]")?.dataset.id);
  if (id) show(id);
});
$("filter-form").addEventListener("submit", (e) => {
  e.preventDefault();
  whileBusy($("filter-btn"), () => load());
});
$("more-btn").addEventListener("click", (e) => whileBusy(e.target, () => load(true)));

// ---- One trace ----

async function show(id) {
  selectedId = id;
  history.replaceState(null, "", `?id=${id}`);
  clearMessage("page-message");
  renderRows();
  try {
    const [trace, prompts] = await Promise.all([
      request("GET", `${TRACES_API}/${id}`), request("GET", PROMPTS_API),
    ]);
    if (selectedId !== id) return;  // another trace was opened meanwhile
    renderDetail(trace, prompts.find(p => p.label === trace.prompt_version));
    $("detail-section").scrollIntoView({ block: "start" });
  } catch (err) {
    if (selectedId !== id) return;
    $("detail-section").hidden = true;
    showMessage("page-message", err.message, "error");
  }
}

function renderDetail(t, prompt) {
  const scores = Object.entries(SCORES).filter(([key]) => typeof t.scores?.[key] === "number");
  $("detail-title").innerHTML = `Trace #${t.id} ${statusBadge(t.status)}`;
  $("detail-body").innerHTML = `
    ${t.error_type ? `<div class="message error">${esc(t.error_message || `Unexpected error: ${t.error_type}`)}</div>` : ""}
    <dl>${definitionList([
      ["Request", OPERATIONS[t.operation] || t.operation],
      ["Ticket", t.ticket_id ? `#${t.ticket_id}` : null],
      ["Time", dateTime(t.created_at)],
      ["Model", modelName(t)],
      ["Prompt version", t.prompt_version],
    ])}</dl>
    <h3>Totals</h3>
    <div class="tiles">${tiles([
      ["Duration", seconds(t.latency_ms)],
      [t.usage_estimated ? "Input tokens (estimated)" : "Input tokens", number(t.input_tokens)],
      [t.usage_estimated ? "Output tokens (estimated)" : "Output tokens", number(t.output_tokens)],
      ["Input cost", splitOf(t, "input_cost")],
      ["Output cost", splitOf(t, "output_cost")],
      ["Total cost", costOf(t)],
    ])}</div>
    ${scores.length ? `
      <h3>Quality scores</h3>
      <div class="tiles">${tiles(scores.map(([key, label]) => [label, percent(t.scores[key])]))}</div>
      <p class="muted">These compare words, not meaning, so a correct paraphrase can score low.</p>` : ""}
    <h3>Steps</h3>
    ${t.spans.map(span => stepHtml(span, t.latency_ms)).join("") || `<p class="muted">No step was recorded.</p>`}
    ${prompt ? `
      <details>
        <summary>Wording of ${esc(prompt.label)}</summary>
        <div class="reply">${esc(prompt.text)}</div>
      </details>` : ""}`;
  $("detail-section").hidden = false;
}

function stepHtml(span, total) {
  // The bar shows when the step ran within the whole request. Older traces have no start time.
  const share = (ms) => Math.min(100, total ? (ms / total) * 100 : 0);
  const bar = span.started_ms === undefined ? "" :
    `<div class="bar-track"><div class="bar-fill ${span.error ? "failed" : ""}" style="margin-left:${share(span.started_ms)}%;width:${share(span.latency_ms)}%"></div></div>`;
  // When the step failed, its last try is the error already shown.
  const earlierTries = (span.failed_calls || []).slice(0, span.error ? -1 : undefined);
  return `
    <div class="step">
      <div class="step-head">
        <strong>${esc(STEPS[span.name] || span.name)}</strong>
        <span class="muted">${esc(duration(span.latency_ms))}</span>
      </div>
      ${bar}
      <div class="muted">${esc(stepText(span))}</div>
      ${span.error ? `<div class="step-error">Failed: ${esc(span.error_message || span.error)}</div>` : ""}
      ${earlierTries.map((f, i) =>
        `<div class="step-error">Try ${i + 1}, ${esc(modelName(f))}: ${esc(f.error)}</div>`).join("")}
      ${span.passages?.length ? passagesHtml(span.passages) : ""}
    </div>`;
}

// Searching takes a few milliseconds and an AI answer takes seconds.
const duration = (ms) => ms < 1000 ? `${ms.toFixed(ms < 10 ? 1 : 0)} ms` : seconds(ms);

function stepText(span) {
  if (span.name === "retrieval") {
    if (span.error) return "";
    const filters = Object.values(span.filters || {}).filter(Boolean);
    return [
      span.cache_hit ? "From the cache" : span.chunks_searched === undefined ? "" : `${count(span.chunks_searched)} passages searched`,
      `${span.candidates} kept`,
      span.semantic === false ? "Only keywords: search by meaning was not available" : "",
      filters.length ? `Only ${filters.flat().join(", ")}` : "",
    ].filter(Boolean).join(" · ");
  }
  if (span.name === "rerank") {
    return span.reranked === undefined ? "" : span.reranked ? `${span.reranked} passages ranked` : "Nothing to rank";
  }
  if (span.name === "tool") return span.tool;
  if (span.name === "generation") {
    if (span.error) return modelName(span);
    return [
      modelName(span),
      `${number(span.input_tokens) ?? "unknown"} tokens in`,
      `${number(span.output_tokens) ?? "unknown"} tokens out`,
      span.usage === "estimated" ? "estimated, not reported by the provider" : "",
      costOf(span),
      typeof span.input_per_million === "number" ? `at ${priceText(span)}` : "",
    ].filter(Boolean).join(" · ");
  }
  return "";
}

function passagesHtml(passages) {
  const use = (p) => p.cited ? badge("Cited", "good") : p.shown_to_model ? badge("Given to the AI") : badge("Not used", "warn");
  return `
    <div class="table-wrap">
      <table>
        <thead><tr><th>Document</th><th>Passage</th><th>Keyword</th><th>Meaning</th><th>Words matched</th><th>Combined</th><th>Use</th></tr></thead>
        <tbody>${passages.map(p => `
          <tr>
            <td>${esc(p.filename)}</td>
            <td>#${esc(p.chunk_id)}</td>
            <td>${p.keyword_score.toFixed(2)}</td>
            <td>${p.vector_score.toFixed(2)}</td>
            <td>${esc(percent(p.coverage))}</td>
            <td>${p.rerank_score.toFixed(2)}</td>
            <td>${use(p)}</td>
          </tr>`).join("")}</tbody>
      </table>
    </div>`;
}

$("status-filter").innerHTML = `<option value="">All</option>` +
  Object.entries(TRACE_STATUS).map(([value, [label]]) => `<option value="${value}">${esc(label)}</option>`).join("");
load();
const wanted = Number(new URLSearchParams(location.search).get("id"));
if (wanted) show(wanted);
