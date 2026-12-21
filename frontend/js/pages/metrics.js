import {
  $, ASSIST_STATUS, METRICS_API, clearMessage, definitionList, esc, percent, request, showMessage, tiles,
  whileBusy,
} from "../common.js";

const count = (value) => value.toLocaleString();
const seconds = (ms) => ms === null ? null : `${(ms / 1000).toFixed(2)} s`;
// Prices come from LLM_PRICING_JSON. Without them the cost is unknown, not zero.
const cost = (value) => value === null ? "Not configured" : `$${value.toFixed(4)}`;

async function load() {
  clearMessage("page-message");
  try {
    const m = await request("GET", METRICS_API);
    $("totals").innerHTML = tiles([
      ["Requests", count(m.requests)],
      ["Errors", `${count(m.errors)} (${percent(m.error_rate)})`],
      ["Average time", seconds(m.average_latency_ms)],
      ["95th percentile time", seconds(m.p95_latency_ms)],
      ["Input tokens", count(m.input_tokens)],
      ["Output tokens", count(m.output_tokens)],
      ["Estimated cost", cost(m.estimated_cost)],
      ["Search cache hits", percent(m.retrieval_cache_hit_rate)],
    ]);
    $("model-rows").innerHTML = Object.entries(m.by_model).map(([model, entry]) => `
      <tr>
        <td>${esc(model)}</td>
        <td>${count(entry.requests)}</td>
        <td>${count(entry.errors)}</td>
        <td>${count(entry.input_tokens)}</td>
        <td>${count(entry.output_tokens)}</td>
        <td>${cost(entry.estimated_cost)}</td>
      </tr>`).join("") || `<tr><td colspan="6" class="muted">No AI requests recorded yet.</td></tr>`;
    $("by-status").innerHTML = breakdown(m.by_status, key => (ASSIST_STATUS[key] || [key])[0]);
    $("by-prompt").innerHTML = breakdown(m.by_prompt_version, key => key);
  } catch (err) {
    showMessage("page-message", err.message, "error");
  }
}

function breakdown(counts, label) {
  const entries = Object.entries(counts);
  return entries.length
    ? definitionList(entries.map(([key, value]) => [label(key), count(value)]))
    : `<dd class="muted">Nothing recorded yet.</dd>`;
}

$("refresh-btn").addEventListener("click", (e) => whileBusy(e.target, load));
load();
